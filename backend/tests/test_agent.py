import uuid
from datetime import date

import pytest
from langchain_core.documents import Document

from agent import graph
from agent.calculator import calculate
from agent.graph import normalize_citations, run_agent
from agent.llm import parse_json
from database import DocumentTable, SessionLocal
from rag.store import store_chunks


@pytest.fixture
def library():
    """A user with two small documents."""
    user_id = uuid.uuid4().hex
    docs = []
    for name, texts in {
        "bio.txt": ["Mitochondria make ATP for the cell.", "Ribosomes build proteins."],
        "history.txt": ["The treaty was signed in 1648."],
    }.items():
        doc_id = uuid.uuid4().hex
        chunks = [
            Document(page_content=t, metadata={"source": name, "chunk_index": i})
            for i, t in enumerate(texts)
        ]
        store_chunks(chunks, doc_id, user_id)
        docs.append({"doc_id": doc_id, "name": name})
    return user_id, docs


@pytest.fixture
def web(monkeypatch):
    """Records web searches and returns one result, or raises if `web.error` is set."""

    class FakeSearch:
        calls, error, broken_engines = [], None, ()

        def __init__(self, **_):
            pass

        def text(self, query, max_results, backend):
            FakeSearch.calls.append(query)
            if backend in FakeSearch.broken_engines:
                raise RuntimeError("No results found.")
            if FakeSearch.error:
                raise FakeSearch.error
            return [{"title": "News", "href": "https://example.com/n", "body": "It rained."}]

    monkeypatch.setattr(graph, "DDGS", FakeSearch)
    return FakeSearch


def ask(question, library, **options):
    user_id, docs = library
    events = list(run_agent(question, user_id, docs, **options))
    return events[-1], [s["node"] for s in events[-1]["steps"]], events


def plan(route="documents", *queries, **extra):
    return {"route": route, "question": "standalone question", "queries": list(queries), **extra}


def graded(**parts):
    return {"parts": [{"part": p, "passages": n} for p, n in parts.items()]}


GOOD = graded(all=[1])
NONE = graded(all=[])
OK = {"unsupported": []}


def test_answers_with_cited_source(model, library):
    model.script(plan("documents", "mitochondria ATP"), GOOD, "They make ATP [1].", OK)
    final, nodes, events = ask("What do mitochondria do?", library)
    assert nodes == ["plan", "retrieve", "grade", "generate", "verify"]
    assert final["answer"] == "They make ATP [1]."
    assert final["grounded"] == "yes"
    assert [s["source"] for s in final["sources"]] == ["bio.txt"]
    assert final["sources"][0]["snippet"] == "Mitochondria make ATP for the cell."
    assert "".join(e["text"] for e in events if e["type"] == "token") == "They make ATP [1]."


@pytest.fixture
def searches(monkeypatch):
    """Replaces search. Each query returns the numbered passages listed for it."""
    results = {}

    def search(queries, user_id, doc_ids):
        return [
            Document(id=str(n), page_content=f"passage {n}", metadata={"source": f"{n}.txt"})
            for n in results[queries[0]]
        ]

    monkeypatch.setattr(graph.retriever, "hybrid_search", search)
    return results


def test_rewrites_until_found_and_stops_at_the_limit(model, library, searches):
    searches.update(a=range(6), b=range(6, 12), c=range(12, 18))
    partial = graded(first=[1], second=[])
    model.script(plan("documents", "a"), partial, {"queries": ["b"]}, NONE, {"queries": ["c"]},
                 graded(first=[2], second=[]), "Partly [1][2].", OK)
    final, nodes, _ = ask("?", library)
    assert nodes.count("rewrite") == 2
    assert "Still missing:\n- second" in model.prompts[2]
    # Passage 0 was kept from the first round, although later rounds did not pick it again.
    assert [s["source"] for s in final["sources"]] == ["0.txt", "12.txt"]


def test_stops_searching_when_nothing_new_turns_up(model, library, searches):
    searches.update(a=range(6), b=range(6))
    model.script(plan("documents", "a"), NONE, {"queries": ["b"]})
    _, nodes, _ = ask("?", library)
    assert nodes == ["plan", "retrieve", "grade", "rewrite", "retrieve", "grade"]


def test_nothing_relevant_gives_not_found_without_asking_the_model(model, library):
    # Three chunks are all there is, so the first search saw everything and is not repeated.
    model.script(plan("documents", "xylophone"), NONE)
    final, nodes, _ = ask("?", library)
    assert final["answer"] == graph.NOT_FOUND
    assert final["sources"] == []
    assert "web_search" not in nodes


def test_falls_back_to_web_only_when_allowed(model, library, web):
    model.script(plan("documents", "rain"), NONE, "It rained [1].", OK)
    final, nodes, _ = ask("?", library, allow_web=True)
    assert "web_search" in nodes
    assert final["sources"][0]["url"] == "https://example.com/n"
    assert final["sources"][0]["web"] is True


def test_web_route_is_refused_when_not_allowed(model, library, web):
    model.script(plan("web", "atp"), GOOD, "ATP [1].", OK)
    _, nodes, _ = ask("?", library)
    assert nodes[1] == "retrieve"
    assert web.calls == []


def test_web_search_tries_the_next_engine(model, library, web):
    web.broken_engines = (graph.WEB_ENGINES[0],)
    model.script(plan("web", "rain today"), "It rained [1].", OK)
    final, _, _ = ask("?", library, allow_web=True)
    assert final["sources"][0]["web"] is True
    assert web.calls == ["rain today"] * 2
    assert str(date.today().year) in model.prompts[0]  # so "latest" means now


def test_web_failure_still_answers(model, library, web):
    web.error = RuntimeError("blocked")
    model.script(plan("web", "rain"))
    final, _, _ = ask("?", library, allow_web=True)
    assert final["answer"] == graph.NOT_FOUND


def test_unsupported_answer_is_corrected_once_then_flagged(model, library):
    bad = {"unsupported": ["signed in 1999"]}
    model.script(plan("documents", "atp"), GOOD, "Bad [1].", bad, "Still bad [1].", bad)
    final, nodes, events = ask("?", library)
    assert nodes.count("generate") == 2
    assert final["answer"] == "Still bad [1]."
    assert final["grounded"] == "no"
    assert "signed in 1999" in model.prompts[4]
    assert [e["type"] for e in events].count("reset") == 1


def test_summary_reads_only_the_chosen_document(model, library):
    model.script(plan("summarize", documents=[2]), "Signed in 1648 [1].", OK)
    _final, nodes, _ = ask("Summarize history", library)
    assert nodes == ["plan", "read_documents", "generate", "verify"]
    assert "1648" in model.prompts[1] and "Mitochondria" not in model.prompts[1]


def test_long_summary_is_sampled_and_says_so(model, library, monkeypatch):
    monkeypatch.setattr(graph, "MAX_SUMMARY_CHUNKS", 2)
    model.script(plan("summarize"), "Summary [1].", OK)
    ask("Summarize", library)
    assert "even sample of 2 out of 3" in model.prompts[1]


def test_scope_limits_the_search(model, library):
    model.script(plan("documents", "treaty mitochondria"), GOOD, "x [1].", OK)
    final, _, _ = ask("?", library, doc_ids=[library[1][1]["doc_id"]])
    assert [s["source"] for s in final["sources"]] == ["history.txt"]
    assert "Mitochondria" not in model.prompts[1]


def test_chat_replies_without_searching(model, library):
    model.script(plan("chat"), "Hello!")
    final, nodes, _ = ask("hi", library)
    assert (final["answer"], nodes) == ("Hello!", ["plan"])


def test_questions_about_the_assistant_know_its_documents(model, library):
    model.script(plan("chat"), "I can answer questions about bio.txt.")
    ask("what u can do", library)
    assert "- bio.txt" in model.prompts[1] and "- history.txt" in model.prompts[1]


def test_the_answer_sees_the_users_own_words(model, library):
    model.script(plan("documents", "atp"), GOOD, "ATP [1].", OK)
    ask("explain ATP in 2 lines, in Hindi", library)
    assert "explain ATP in 2 lines, in Hindi" in model.prompts[2]


def test_invalid_json_falls_back_to_plain_search(model, library):
    # Plan, grade and verify are each asked twice before the fallback.
    model.script("?", "?", "?", "?", "ATP [1].", "?", "?")
    final, _, _ = ask("mitochondria ATP", library)
    assert final["answer"] == "ATP [1]."
    assert final["grounded"] == "unchecked"


def test_other_users_documents_are_never_found(model, library):
    model.script(plan("documents", "mitochondria ATP"))
    final, _, _ = ask("mitochondria", ("someone-else", []))
    assert final["answer"].startswith(graph.NOT_FOUND)
    assert "Upload" in final["answer"]


@pytest.mark.parametrize("text, expected", [
    ("a [1, 2] b", "a [1][2] b"),
    ("a 【1】 and 【2†L3】", "a [1] and [2]"),
    ("made up [7]", "made up "),
    ("items[0] and [1](http://x)", "items[0] and [1](http://x)"),
])
def test_normalize_citations(text, expected):
    assert normalize_citations(text, 2) == expected


def test_parse_json_skips_text_around_the_object():
    reply = 'Given {x}, I say:\n```json\n{"parts": [{"part": "a", "passages": [1]}]}\n```'
    assert parse_json(reply, graph.Grade) == graph.Grade.model_validate(graded(a=[1]))
    assert parse_json("no json", graph.Grade) is None


def task(question, query, *documents):
    return {"question": question, "query": query, "documents": list(documents)}


def test_deep_research_covers_each_question_then_fills_gaps(model, library):
    model.script(
        {"question": "full request", "tasks": [task("Energy?", "ATP", 1), task("War?", "aliens", 2)]},
        GOOD, NONE, {"tasks": [task("Treaty?", "treaty signed", 2)]}, GOOD, "Report [1][2].", OK,
    )
    final, nodes, _ = ask("Compare everything", library, deep=True)
    assert nodes == [
        "outline", "investigate", "investigate", "review", "investigate", "generate", "verify",
    ]
    assert "Mitochondria" in model.prompts[1] and "treaty" not in model.prompts[1]  # only its document
    assert "- War? (nothing found)" in model.prompts[3]
    assert "what the documents do not say about: War?" in model.prompts[5]
    assert [s["source"] for s in final["sources"]] == ["bio.txt", "history.txt"]


def test_deep_research_uses_the_web_only_for_what_documents_lack(model, library, web):
    model.script({"tasks": [task("Energy?", "ATP"), task("Rain?", "rain")]},
                 GOOD, NONE, {"tasks": []}, "Report [1][2].", OK)
    final, _, _ = ask("?", library, deep=True, allow_web=True)
    assert web.calls == ["rain"]
    assert [s["web"] for s in final["sources"]] == [False, True]


def test_small_talk_is_not_researched(model, library):
    model.script({"tasks": []}, plan("chat"), "Hello!")
    final, _, _ = ask("hi", library, deep=True)
    assert final["answer"] == "Hello!"


@pytest.fixture
def sales(library):
    user_id, docs = library
    doc_id = uuid.uuid4().hex
    with SessionLocal() as db:
        db.add(DocumentTable(doc_id=doc_id, columns=["Region", "Amount"], rows=[["North", 5], ["South", 7]]))
        db.commit()
    return user_id, [*docs, {"doc_id": doc_id, "name": "sales.csv", "columns": ["Region", "Amount"]}]


def test_table_questions_run_a_query_and_fix_its_mistakes(model, sales):
    model.script(
        plan("table", documents=[3]), {"sql": 'SELECT SUM("Amout") FROM t1 x, nope'},
        {"sql": 'SELECT SUM("Amount") AS "Total" FROM t1'}, "The total is 12 [1].", OK,
    )
    final, nodes, _ = ask("Total sales?", sales)
    assert nodes == ["plan", "query_table", "generate", "verify"]
    assert "sales.csv (table with columns: Region, Amount)" in model.prompts[0]
    assert "no such table: nope" in model.prompts[2]
    assert final["sources"][0]["source"] == "sales.csv"
    assert "Total\n12" in final["sources"][0]["snippet"]


def test_a_table_that_cannot_answer_falls_back_to_search(model, sales):
    model.script(plan("table", "mitochondria ATP"), {"sql": ""}, GOOD, "ATP [1].", OK)
    _, nodes, _ = ask("?", sales)
    assert nodes[:3] == ["plan", "query_table", "retrieve"]


def test_arithmetic_is_done_by_the_calculator(model, library):
    sums = [{"label": "Years since", "expression": "2024 - 1648"}, {"label": "Bad", "expression": "x()"}]
    model.script(plan("documents", "treaty", calculate=True), GOOD, {"calculations": sums}, "376 [1].", OK)
    _, nodes, _ = ask("How long ago?", library)
    assert nodes == ["plan", "retrieve", "grade", "calculate", "generate", "verify"]
    for prompt in model.prompts[3:5]:  # the answer and its check
        assert "Years since: 2024 - 1648 = 376" in prompt and "Bad" not in prompt


@pytest.mark.parametrize("expression, result", [
    ("(120 - 100) / 100 * 100", "20"), ("round(10 / 3, 2)", "3.33"), ("-2 ** 2", "-4"),
    ("12345678901 + 1", "12345678902"),
])
def test_calculator(expression, result):
    assert calculate(expression) == result


@pytest.mark.parametrize("expression", [
    "1 / 0", "9 ** 9 ** 9", "__import__('os')", "(1).real", "'a' * 9", "1 +", "True", "(-1) ** 0.5",
])
def test_calculator_refuses_anything_else(expression):
    with pytest.raises(ValueError):
        calculate(expression)
