import uuid

import pytest
from langchain_core.documents import Document

from agent import graph
from agent.graph import normalize_citations, run_agent
from agent.llm import parse_json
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
        calls, error = [], None

        def __init__(self, **_):
            pass

        def text(self, query, max_results):
            FakeSearch.calls.append(query)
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


GOOD = {"relevant": [1], "sufficient": True}
NONE = {"relevant": [], "sufficient": False}
OK = {"grounded": True}


def test_answers_with_cited_source(model, library):
    model.script(plan("documents", "mitochondria ATP"), GOOD, "They make ATP [1].", OK)
    final, nodes, events = ask("What do mitochondria do?", library)
    assert nodes == ["plan", "retrieve", "grade", "generate", "verify"]
    assert final["answer"] == "They make ATP [1]."
    assert final["grounded"] == "yes"
    assert [s["source"] for s in final["sources"]] == ["bio.txt"]
    assert "Mitochondria" in final["sources"][0]["snippet"]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "They make ATP [1]."


def test_rewrites_until_found_and_stops_at_the_limit(model, library):
    partial = {"relevant": [1], "sufficient": False}
    model.script(plan("documents", "atp"), partial, {"queries": ["energy"]}, {"queries": ["power"]},
                 "Partly [1].", OK)
    final, nodes, _ = ask("?", library)
    # The library is tiny, so later searches find nothing new and need no grading call.
    assert nodes.count("rewrite") == 2
    assert nodes[-2:] == ["generate", "verify"]
    assert len(final["sources"]) == 1  # the early find survived the later empty rounds


def test_nothing_relevant_gives_not_found_without_asking_the_model(model, library):
    model.script(plan("documents", "xylophone"), NONE, {"queries": ["a"]}, {"queries": ["b"]})
    final, nodes, _ = ask("?", library)
    assert final["answer"] == graph.NOT_FOUND
    assert final["sources"] == []
    assert "web_search" not in nodes


def test_falls_back_to_web_only_when_allowed(model, library, web):
    model.script(plan("documents", "rain"), NONE, {"queries": ["a"]}, {"queries": ["b"]},
                 "It rained [1].", OK)
    final, nodes, _ = ask("?", library, allow_web=True)
    assert "web_search" in nodes
    assert final["sources"][0]["url"] == "https://example.com/n"
    assert final["sources"][0]["web"] is True


def test_web_route_is_refused_when_not_allowed(model, library, web):
    model.script(plan("web", "atp"), GOOD, "ATP [1].", OK)
    _, nodes, _ = ask("?", library)
    assert nodes[1] == "retrieve"
    assert web.calls == []


def test_web_failure_still_answers(model, library, web):
    web.error = RuntimeError("blocked")
    model.script(plan("web", "rain"))
    final, _, _ = ask("?", library, allow_web=True)
    assert final["answer"] == graph.NOT_FOUND


def test_unsupported_answer_is_corrected_once_then_flagged(model, library):
    bad = {"grounded": False, "problem": "The date is invented"}
    model.script(plan("documents", "atp"), GOOD, "Bad [1].", bad, "Still bad [1].", bad)
    final, nodes, events = ask("?", library)
    assert nodes.count("generate") == 2
    assert final["answer"] == "Still bad [1]."
    assert final["grounded"] == "no"
    assert "The date is invented" in model.prompts[4]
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
    reply = 'Given {x}, I say:\n```json\n{"relevant": [1], "sufficient": true}\n```'
    assert parse_json(reply, graph.Grade) == graph.Grade(relevant=[1], sufficient=True)
    assert parse_json("no json", graph.Grade) is None
