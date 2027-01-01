"""The agent: a LangGraph workflow that plans, searches, checks its own work, and retries.

    plan ─┬─ documents → retrieve → grade ─┬─ enough ───────────→ generate → verify → done
          │                 ↑              ├─ not enough → rewrite     ↑         │
          │                 └──────────────┼──────┘                    ├─────────┘ unsupported
          │                                └─ out of retries → web ────┤
          ├─ summarize → read documents ───────────────────────────────┤
          ├─ web → web search ─────────────────────────────────────────┤
          ├─ table → query the rows ───────────────────────────────────┘
          └─ chat → reply → done

A question that needs arithmetic passes through "calculate" just before "generate".

Deep research takes its own way to the same "generate" step:

    outline → investigate (once per question) → review ─┬─ gaps → investigate
                                                        └─ enough → generate
"""
import logging
import operator
import re
import sqlite3
from collections.abc import Iterator
from typing import Annotated, Literal, TypedDict

from ddgs import DDGS
from langchain_core.documents import Document
from langgraph.graph import END, START, StateGraph
from langgraph.types import StreamWriter
from pydantic import BaseModel, Field

from agent import llm, prompts
from agent.calculator import calculate as evaluate
from config import (
    MAX_CONTEXT_CHUNKS,
    MAX_REGENERATIONS,
    MAX_RESEARCH_CHUNKS,
    MAX_RESEARCH_QUESTIONS,
    MAX_REWRITES,
    MAX_SUMMARY_CHUNKS,
    RETRIEVAL_K,
    WEB_SEARCH_ENABLED,
)
from rag import retriever, store, tables

logger = logging.getLogger(__name__)

# Named because the library's automatic choice often returns nothing.
WEB_ENGINES = ("duckduckgo", "bing", "brave")
MAX_MEMORY_LENGTH = 200
MAX_TABLES = 3  # tables one query may use
RESEARCH_EXTRA = 2  # questions the review may add
RESEARCH_KEEP = 4  # passages kept per research question
NOT_FOUND = "I couldn't find anything about this in your documents."


class Plan(BaseModel):
    route: Literal["documents", "summarize", "table", "web", "chat"] = "documents"
    question: str = ""
    queries: list[str] = Field(default_factory=list)
    documents: list[int] = Field(default_factory=list)
    calculate: bool = False
    remember: list[str] = Field(default_factory=list)
    forget: list[int] = Field(default_factory=list)  # positions in the list it was shown


class TableQuery(BaseModel):
    sql: str


class Calculation(BaseModel):
    label: str
    expression: str


class Calculations(BaseModel):
    calculations: list[Calculation]


class Part(BaseModel):
    part: str
    passages: list[int]


class Grade(BaseModel):
    """Which passages answer each part of the question."""
    parts: list[Part] = Field(min_length=1)


class Rewrite(BaseModel):
    queries: list[str] = Field(min_length=1)


class Verdict(BaseModel):
    unsupported: list[str]  # claims quoted from the answer
    followups: list[str] = Field(default_factory=list)


class Task(BaseModel):
    question: str = Field(min_length=1)
    query: str = Field(min_length=1)
    documents: list[int] = Field(default_factory=list)


class Outline(BaseModel):
    question: str = ""
    tasks: list[Task]


class Gaps(BaseModel):
    tasks: list[Task]


class State(TypedDict, total=False):
    # Input
    user_id: str
    original_question: str
    history: list[dict]
    library: list[dict]  # the documents in scope: {"doc_id", "name"}
    doc_ids: list[str] | None  # None searches everything the user has
    allow_web: bool
    memories: list[dict]  # {"id", "text"}; new ones have no id until they are saved
    deep: bool  # research in several steps and write a report
    # Working memory
    route: str
    question: str  # the question, rewritten to stand alone
    queries: list[str]  # searches to run next
    tried: Annotated[list[str], operator.add]
    summary_ids: list[str] | None
    table_ids: list[str]
    calculate: bool  # the answer needs arithmetic
    calculations: str
    candidates: list[Document]  # found, not yet graded
    seen: Annotated[list[str], operator.add]  # ids already graded
    documents: list[Document]  # passages the answer may use
    sufficient: bool
    missing: list[str]  # parts of the question no passage answers yet
    exhausted: bool  # another search is unlikely to find anything new
    rewrites: int
    tasks: list[Task]  # research questions still to do
    findings: Annotated[list[dict], operator.add]  # {"question", "answered"} for each one done
    reviewed: bool
    note: str
    feedback: str
    regenerations: int
    # Output
    answer: str
    grounded: str
    followups: list[str]
    remember: list[str]
    forget: list[int]  # ids
    steps: Annotated[list[dict], operator.add]


def _step(node: str, title: str, detail: str = "") -> list[dict]:
    return [{"node": node, "title": title, "detail": detail}]


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def _clean_queries(queries: list[str], limit: int) -> list[str]:
    return list(dict.fromkeys(q.strip() for q in queries if q.strip()))[:limit]


def _pick(numbers: list[int], library: list[dict]) -> list[str]:
    """The ids of the documents a model chose by number."""
    return [library[n - 1]["doc_id"] for n in numbers if 1 <= n <= len(library)]


# ── Nodes ────────────────────────────────────────────────────────────────────


def plan(state: State) -> dict:
    library = state["library"]
    original = state["original_question"]
    result = llm.decide(
        prompts.plan(original, state["history"], library, state["allow_web"], state["memories"]),
        Plan,
    ) or Plan()

    route = result.route
    table_ids = [d["doc_id"] for d in library if d.get("columns")]
    if route == "web" and not state["allow_web"] or route == "table" and not table_ids:
        route = "documents"
    chosen = _pick(result.documents, library)
    question = result.question.strip() or original
    queries = _clean_queries(result.queries, 3) or [question]

    titles = {
        "documents": "Planned a document search",
        "summarize": "Planned a document summary",
        "table": "Planned a calculation over a table",
        "web": "Planned a web search",
        "chat": "Replying directly",
    }
    detail = "; ".join(queries) if route in {"documents", "web"} else ""

    memories = state["memories"]
    dropped = [m for n, m in enumerate(memories, start=1) if n in result.forget]
    known = {m["text"].casefold() for m in memories if m not in dropped}
    remember = [
        text[:MAX_MEMORY_LENGTH] for text in _clean_queries(result.remember, 3)
        if text.casefold() not in known
    ]
    noted = _step("forget", "Forgot", "; ".join(m["text"] for m in dropped)) if dropped else []
    noted += _step("remember", "Remembered for every chat", "; ".join(remember)) if remember else []
    return {
        "memories": [m for m in memories if m not in dropped] + [{"text": t} for t in remember],
        "remember": remember,
        "forget": [m["id"] for m in dropped],
        "route": route,
        "question": question,
        "queries": queries,
        "summary_ids": chosen or state["doc_ids"],
        "table_ids": [i for i in table_ids if i in chosen] or table_ids,
        "calculate": result.calculate,
        "documents": [],
        "rewrites": 0,
        "regenerations": 0,
        "steps": _step("plan", titles[route], detail) + noted,
    }


def retrieve(state: State) -> dict:
    found = retriever.hybrid_search(state["queries"], state["user_id"], state["doc_ids"])
    seen = set(state.get("seen", []))
    fresh = [d for d in found if d.id not in seen]
    return {
        "candidates": fresh,
        # Fewer results than asked for means the search already returned every chunk there is.
        "exhausted": not fresh or len(found) < RETRIEVAL_K,
        "seen": [d.id for d in fresh],
        "tried": state["queries"],
        "steps": _step(
            "retrieve", f"Found {_count(len(fresh), 'new passage')}", "; ".join(state["queries"])
        ),
    }


def grade(state: State) -> dict:
    candidates, kept = state["candidates"], state["documents"]
    if not candidates:
        return {"sufficient": False, "steps": _step("grade", "Nothing new to review")}

    # Grade together with what is already kept: "sufficient" is about the whole set.
    pool = kept + candidates
    result = llm.decide(prompts.grade(state["question"], pool), Grade)
    if result is None:  # could not judge, so trust the search ranking
        return {
            "documents": pool[:MAX_CONTEXT_CHUNKS],
            "sufficient": True,
            "steps": _step("grade", "Kept the top search results"),
        }
    relevant = {n for part in result.parts for n in part.passages if 1 <= n <= len(pool)}
    missing = [p.part for p in result.parts if not relevant.intersection(p.passages)]
    # Never drop a passage an earlier round accepted.
    documents = kept + [
        d for n, d in enumerate(pool, start=1) if n > len(kept) and n in relevant
    ]
    documents = documents[:MAX_CONTEXT_CHUNKS]
    return {
        "documents": documents,
        "sufficient": not missing,
        "missing": missing,
        "steps": _step(
            "grade",
            f"Kept {_count(len(documents), 'relevant passage')}",
            f"Still missing: {'; '.join(missing)}" if missing else "Enough to answer",
        ),
    }


def rewrite(state: State) -> dict:
    missing = state.get("missing") or [state["question"]]
    result = llm.decide(prompts.rewrite(state["question"], missing, state["tried"]), Rewrite)
    queries = _clean_queries(result.queries if result else [], 2) or [state["question"]]
    return {
        "queries": queries,
        "rewrites": state["rewrites"] + 1,
        "steps": _step("rewrite", "Trying a different search", "; ".join(queries)),
    }


def read_documents(state: State) -> dict:
    """Load whole documents for a summary, sampling evenly when they are too long."""
    chunks = store.get_chunks(state["user_id"], state["summary_ids"])
    total = len(chunks)
    note = ""
    if total > MAX_SUMMARY_CHUNKS:
        chunks = store.sample(chunks, MAX_SUMMARY_CHUNKS)
        note = (
            f"\nThe passages are an even sample of {len(chunks)} out of {total} sections. "
            "Mention that the summary is based on a sample.\n"
        )
    return {
        "documents": chunks,
        "note": note,
        "steps": _step("read_documents", f"Read {len(chunks)} of {_count(total, 'section')}"),
    }


def _web_results(query: str) -> list[Document]:
    for engine in WEB_ENGINES:
        try:
            results = DDGS(timeout=10).text(query, max_results=5, backend=engine)
        except Exception as error:  # blocked or no results, so try the next one
            logger.warning("Web search with %s failed: %s", engine, error)
            continue
        return [
            Document(
                id=f"web:{r['href']}",
                page_content=r["body"],
                metadata={"source": r["title"], "url": r["href"], "web": True},
            )
            for r in results if r.get("body") and r.get("href")
        ]
    return []


def web_search(state: State) -> dict:
    # After a document search, look only for what the documents did not answer.
    query = state["queries"][0] if state["route"] == "web" else (
        state.get("missing") or [state["question"]]
    )[0]
    docs = _web_results(query)
    if not docs:
        return {"steps": _step("web_search", "Web search found nothing", query)}
    return {
        "documents": state["documents"] + docs,
        "steps": _step("web_search", f"Found {_count(len(docs), 'web result')}", query),
    }


def query_table(state: State) -> dict:
    """Answer from every row of a table by running a query, instead of reading a few passages."""
    chosen = [d for d in state["library"] if d["doc_id"] in state["table_ids"]][:MAX_TABLES]
    found = tables.load_tables(chosen)
    description, error = tables.describe(found), ""
    for _ in range(2):
        # The stronger model, because a wrong query gives a wrong answer that looks right.
        result = llm.decide(
            prompts.table_query(state["question"], description, error), TableQuery, fast=False
        )
        if not result or not result.sql.strip():
            break
        try:
            columns, rows, cut = tables.run_sql(found, result.sql)
        except (sqlite3.Error, sqlite3.Warning) as problem:
            error = str(problem)
            continue
        lines = [" | ".join("" if v is None else str(v) for v in row) for row in rows]
        names = ", ".join(t.name for t in found)
        text = (
            f"Worked out from all {sum(len(t.rows) for t in found)} rows, to answer: "
            f"{state['question']}\n\n"
            + "\n".join([" | ".join(columns), *(lines or ["(no matching rows)"])])
            + (f"\n(only the first {len(rows)} results are shown)" if cut else "")
            + f"\n\nQuery: {result.sql}"
        )
        return {
            "documents": [Document(id="table", page_content=text, metadata={"source": names})],
            "steps": _step("query_table", f"Calculated over {names}", result.sql),
        }
    return {"steps": _step("query_table", "The table could not answer this, so searching instead", error)}


def calculate(state: State) -> dict:
    result = llm.decide(prompts.calculate(state["question"], state["documents"]), Calculations)
    lines = []
    for item in result.calculations[:8] if result else []:
        try:
            lines.append(f"{item.label}: {item.expression} = {evaluate(item.expression)}")
        except ValueError as error:
            logger.info("Skipped the calculation %r: %s", item.expression, error)
    if not lines:
        return {"steps": _step("calculate", "No calculation was possible")}
    return {
        "calculations": prompts.calculation_note(lines),
        "steps": _step("calculate", "Did the math", "; ".join(lines)),
    }


def outline(state: State) -> dict:
    original = state["original_question"]
    result = llm.decide(
        prompts.outline(original, state["history"], state["library"], MAX_RESEARCH_QUESTIONS),
        Outline,
    )
    if not result or not result.tasks:
        return {"tasks": []}  # nothing to research, so it is handled like any other message
    tasks = result.tasks[:MAX_RESEARCH_QUESTIONS]
    return {
        "question": result.question.strip() or original,
        "tasks": tasks,
        "documents": [],
        "regenerations": 0,
        "steps": _step(
            "outline", f"Split this into {_count(len(tasks), 'research question')}",
            " ".join(t.question for t in tasks),
        ),
    }


def investigate(state: State) -> dict:
    """Research one question: search, and keep the passages that answer it."""
    task, *rest = state["tasks"]
    found = retriever.hybrid_search(
        [task.query], state["user_id"], _pick(task.documents, state["library"]) or state["doc_ids"]
    )
    relevant = []
    if found:
        result = llm.decide(prompts.grade(task.question, found), Grade)
        if result is None:  # could not judge, so trust the search ranking
            relevant = found
        else:
            numbers = {n for part in result.parts for n in part.passages}
            relevant = [d for n, d in enumerate(found, start=1) if n in numbers]
    if not relevant and state["allow_web"]:
        relevant = _web_results(task.query)
    relevant = relevant[:RESEARCH_KEEP]
    known = {d.id for d in state["documents"]}
    documents = state["documents"] + [d for d in relevant if d.id not in known]
    return {
        "tasks": rest,
        "documents": documents[:MAX_RESEARCH_CHUNKS],
        "findings": [{"question": task.question, "answered": bool(relevant)}],
        "steps": _step(
            "investigate", task.question,
            f"Found {_count(len(relevant), 'useful passage')}" if relevant else "Found nothing useful",
        ),
    }


def review(state: State) -> dict:
    """Look for gaps before writing, and research those too."""
    result = llm.decide(
        prompts.review(
            state["question"], state["findings"], state["documents"], state["library"],
            RESEARCH_EXTRA,
        ),
        Gaps,
    )
    tasks = result.tasks[:RESEARCH_EXTRA] if result else []
    return {
        "tasks": tasks,
        "reviewed": True,
        "steps": _step(
            "review", "Looking into what is missing" if tasks else "Checked for gaps",
            " ".join(t.question for t in tasks),
        ),
    }


def _stream(prompt: str, writer: StreamWriter) -> str:
    parts = []
    for chunk in llm.get_llm().stream(prompt):
        if chunk.text:
            parts.append(chunk.text)
            writer({"type": "token", "text": chunk.text})
    return "".join(parts)


def chat(state: State, writer: StreamWriter) -> dict:
    text = _stream(
        prompts.chat(
            state["original_question"], state["history"], state["library"], state["allow_web"],
            state["memories"],
        ),
        writer,
    )
    return {"answer": text, "grounded": "unchecked"}


def generate(state: State, writer: StreamWriter) -> dict:
    docs = state["documents"]
    if not docs:
        hint = "" if state["library"] else " Upload a file or add a web page to get started."
        return {"answer": NOT_FOUND + hint, "grounded": "unchecked"}
    feedback = state.get("feedback", "")
    if feedback:
        writer({"type": "reset"})
    findings = state.get("findings")
    note = prompts.report_note(findings) if findings else (
        state.get("note", "") + state.get("calculations", "")
    )
    prompt = prompts.answer(
        state["question"],
        state["original_question"],
        state["history"],
        docs,
        note + prompts.memory_note(state["memories"]),
        feedback,
    )
    text = normalize_citations(_stream(prompt, writer), len(docs))
    return {
        "answer": text,
        "steps": _step("generate", (
            "Corrected the answer" if feedback
            else "Wrote the report" if findings else "Wrote the answer"
        )),
    }


def verify(state: State) -> dict:
    # The stronger model is better at spotting a true fact that the passages never mention.
    result = llm.decide(
        prompts.verify(
            state["question"], state["answer"], state["documents"], state.get("calculations", "")
        ),
        Verdict,
        fast=False,
    )
    if result is None:
        return {"grounded": "unchecked", "steps": _step("verify", "Could not check the answer")}
    followups = _clean_queries(result.followups, 3)
    if not result.unsupported:
        return {
            "grounded": "yes",
            "followups": followups,
            "steps": _step("verify", "Checked against the sources"),
        }
    problem = "; ".join(result.unsupported)
    return {
        "grounded": "no",
        "followups": followups,
        "feedback": problem,
        "regenerations": state["regenerations"] + 1,
        "steps": _step("verify", "Found unsupported claims", problem),
    }


# ── Routing ──────────────────────────────────────────────────────────────────


def start(state: State) -> str:
    return "outline" if state["deep"] and (state["library"] or state["allow_web"]) else "plan"


def after_outline(state: State) -> str:
    return "investigate" if state["tasks"] else "plan"


def after_research(state: State) -> str:
    if state["tasks"]:
        return "investigate"
    return "generate" if state.get("reviewed") else "review"


def after_plan(state: State) -> str:
    return {
        "documents": "retrieve", "summarize": "read_documents", "table": "query_table",
        "web": "web_search", "chat": "chat",
    }[state["route"]]


def ready(state: State) -> str:
    return "calculate" if state.get("calculate") and state["documents"] else "generate"


def after_query_table(state: State) -> str:
    return "generate" if state["documents"] else "retrieve"


def after_grade(state: State) -> str:
    if state["sufficient"]:
        return ready(state)
    if not state["exhausted"] and state["rewrites"] < MAX_REWRITES:
        return "rewrite"
    return "web_search" if state["allow_web"] else ready(state)


def after_generate(state: State) -> str:
    return "verify" if state["documents"] else END


def after_verify(state: State) -> str:
    if state["grounded"] == "no" and state["regenerations"] <= MAX_REGENERATIONS:
        return "generate"
    return END


def build_graph():
    graph = StateGraph(State)
    for node in (
        plan, retrieve, grade, rewrite, read_documents, web_search, chat, generate, verify,
        outline, investigate, review, query_table, calculate,
    ):
        graph.add_node(node.__name__, node)
    graph.add_conditional_edges(START, start, ["plan", "outline"])
    graph.add_conditional_edges("outline", after_outline, ["investigate", "plan"])
    graph.add_conditional_edges("investigate", after_research, ["investigate", "review", "generate"])
    graph.add_conditional_edges("review", after_research, ["investigate", "generate"])
    graph.add_conditional_edges(
        "plan", after_plan, ["retrieve", "read_documents", "query_table", "web_search", "chat"]
    )
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges("grade", after_grade, ["generate", "calculate", "rewrite", "web_search"])
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("read_documents", "generate")
    graph.add_conditional_edges("web_search", ready, ["generate", "calculate"])
    graph.add_conditional_edges("query_table", after_query_table, ["generate", "retrieve"])
    graph.add_edge("calculate", "generate")
    graph.add_conditional_edges("generate", after_generate, ["verify", END])
    graph.add_conditional_edges("verify", after_verify, ["generate", END])
    graph.add_edge("chat", END)
    return graph.compile()


AGENT = build_graph()


# ── Citations and entry point ────────────────────────────────────────────────


def normalize_citations(text: str, count: int) -> str:
    """Rewrite 【1】 and [1, 2] as [1] and [1][2], and drop citations to passages that don't exist."""
    text = re.sub(r"【(\d+)[^】]*】", r"[\1]", text)
    text = re.sub(
        r"\[(\d+(?:\s*,\s*\d+)+)\]",
        lambda m: "".join(f"[{n.strip()}]" for n in m[1].split(",")),
        text,
    )
    # The lookbehind leaves code such as items[0] alone.
    return re.sub(
        r"(?<!\w)\[(\d+)\](?!\()", lambda m: m[0] if 1 <= int(m[1]) <= count else "", text
    )


def cited_sources(answer: str, docs: list[Document]) -> list[dict]:
    numbers = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer)})
    return [
        {
            "number": n,
            "source": store.source_name(docs[n - 1]),
            "page": docs[n - 1].metadata.get("page"),
            "url": docs[n - 1].metadata.get("url"),
            "web": docs[n - 1].metadata.get("web", False),
            "snippet": docs[n - 1].page_content,
        }
        for n in numbers if 1 <= n <= len(docs)
    ]


def run_agent(
    question: str,
    user_id: str,
    library: list[dict],
    history: list[dict] | None = None,
    doc_ids: list[str] | None = None,
    allow_web: bool = False,
    deep: bool = False,
    memories: list[dict] | None = None,
) -> Iterator[dict]:
    """Answer a question, yielding events as the agent works.

    Events: {"type": "step"}, {"type": "token"}, {"type": "reset"} (discard the tokens so far),
    and finally one {"type": "final"} with the answer, sources, steps and grounded flag.
    """
    state: dict = {
        "user_id": user_id,
        "original_question": question,
        "history": history or [],
        "library": library,
        "doc_ids": doc_ids or None,
        "allow_web": allow_web and WEB_SEARCH_ENABLED,
        "deep": deep,
        "memories": memories or [],
    }
    stream = AGENT.stream(state, {"recursion_limit": 60}, stream_mode=["custom", "updates"])
    steps: list[dict] = []
    result = {"documents": []}
    for mode, data in stream:
        if mode == "custom":
            yield data
            continue
        for update in data.values():
            for step in update.get("steps", []):
                steps.append(step)
                yield {"type": "step", **step}
            result.update({k: v for k, v in update.items() if k != "steps"})
    yield {
        "type": "final",
        "answer": result["answer"],
        "sources": cited_sources(result["answer"], result["documents"]),
        "steps": steps,
        "grounded": result["grounded"],
        "followups": result.get("followups", []),
        "remember": result.get("remember", []),
        "forget": result.get("forget", []),
    }
