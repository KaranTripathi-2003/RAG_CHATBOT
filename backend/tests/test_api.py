import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import groq
import httpx
import pytest
from langchain_core import exceptions as model_errors

import config
from api import describe_error, get_memories
from database import DocumentTable, SessionLocal


def upload(client, name="bio.txt", data=b"Mitochondria make ATP."):
    return client.post("/api/ingest", files={"file": (name, data)})


def new_session(client):
    return client.post("/api/sessions/create").json()["session_id"]


ANSWER = (
    {"route": "documents", "question": "q", "queries": ["mitochondria"]},
    {"parts": [{"part": "q", "passages": [1]}]}, "They make ATP [1].", {"unsupported": []},
)


def test_upload_ask_and_read_back(client, model):
    assert upload(client).json()["name"] == "bio.txt"
    assert os.listdir(config.UPLOAD_DIR) == []  # the original file is not kept
    session = new_session(client)
    model.script(*ANSWER)
    body = client.post("/api/query", json={"question": "What?", "session_id": session}).json()
    assert body["answer"] == "They make ATP [1]."
    assert body["sources"][0]["source"] == "bio.txt"

    messages = client.get(f"/api/sessions/{session}/messages").json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["sources"] == body["sources"]
    assert messages[1]["grounded"] == "yes"
    assert client.get("/api/sessions").json()[0]["title"] == "What?"

    model.script({"route": "chat"}, "You asked about ATP.")
    client.post("/api/query", json={"question": "And before?", "session_id": session})
    assert "They make ATP [1]." in model.prompts[0]  # the planner sees the conversation


def test_stream_sends_steps_then_tokens_then_final(client, model):
    upload(client)
    model.script(*ANSWER)
    body = {"question": "What?", "session_id": new_session(client)}
    lines = client.post("/api/query/stream", json=body).text.strip().split("\n\n")
    types = [json.loads(line.removeprefix("data: "))["type"] for line in lines]
    assert types[0] == "step" and "token" in types and types[-1] == "final"


def test_model_errors_are_explained_and_not_saved(client, model):
    session = new_session(client)
    response = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    error = groq.RateLimitError("org-secret-id: try again in 14m24s", response=response, body=None)
    body = {"question": "What?", "session_id": session}

    model.script(error, error)  # both models have reached their limit
    reply = client.post("/api/query", json=body)
    assert reply.status_code == 429 and "org-secret-id" not in reply.text
    assert "Try again in 14m." in reply.text
    model.script(error, error)  # both models have reached their limit
    event = json.loads(client.post("/api/query/stream", json=body).text.removeprefix("data: "))
    assert event["type"] == "error" and "rate limit" in event["message"]
    assert client.get(f"/api/sessions/{session}/messages").json() == []


def test_missing_api_key_is_explained(client, monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", "")
    body = {"question": "What?", "session_id": new_session(client)}
    reply = client.post("/api/query/stream", json=body)
    assert reply.status_code == 503 and "GROQ_API_KEY" in reply.json()["detail"]


def test_users_cannot_reach_each_others_data(new_client):
    alice, bob = new_client(), new_client()
    doc_id = upload(alice).json()["doc_id"]
    session = new_session(alice)
    assert bob.get("/api/documents").json() == []
    assert bob.delete(f"/api/documents/{doc_id}").status_code == 404
    assert bob.get(f"/api/sessions/{session}/messages").status_code == 404
    assert bob.delete(f"/api/sessions/{session}").status_code == 404
    body = {"question": "What?", "session_id": session}
    assert bob.post("/api/query", json=body).status_code == 404
    assert bob.post("/api/query/stream", json=body).status_code == 404


def test_delete_document(client):
    doc_id = upload(client).json()["doc_id"]
    assert client.delete(f"/api/documents/{doc_id}").status_code == 200
    assert client.get("/api/documents").json() == []


@pytest.mark.parametrize("name, data, status", [
    ("x.exe", b"x", 400), ("x.pdf", b"not a pdf", 400), ("x.txt", b"", 400),
])
def test_bad_uploads_get_a_clear_error(client, name, data, status):
    assert upload(client, name, data).status_code == status
    assert client.get("/api/documents").json() == []
    assert os.listdir(config.UPLOAD_DIR) == []


def test_upload_limits_and_path_traversal(client, monkeypatch):
    assert upload(client, "../../evil.txt").json()["name"] == "evil.txt"
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 0)
    assert upload(client).status_code == 413
    assert client.get("/api/health").json()["max_upload_mb"] == 0  # the upload box shows this


def test_auth(client):
    me = client.get("/api/auth/me").json()
    login = {"username": me["username"], "password": "correct horse"}
    assert client.post("/api/auth/login", json=login).status_code == 200
    assert client.post("/api/auth/login", json={**login, "password": "no"}).status_code == 401
    assert client.post("/api/auth/login", json={**login, "password": "x" * 100}).status_code == 401
    signup = {"username": "someone", "email": "a@b.co", "password": "é" * 40}
    assert client.post("/api/auth/signup", json=signup).status_code == 422  # 80 bytes
    bad = {"Authorization": "Bearer nope"}
    assert client.get("/api/auth/me", headers=bad).status_code == 401


def test_database_from_the_first_version_is_upgraded(tmp_path):
    db = sqlite3.connect(tmp_path / "database.db")
    db.execute("CREATE TABLE chat_messages (id INTEGER PRIMARY KEY, session_id INTEGER, "
               "role VARCHAR NOT NULL, content TEXT NOT NULL, timestamp DATETIME)")
    db.execute("INSERT INTO chat_messages VALUES (1, 1, 'user', 'old message', NULL)")
    db.commit()
    db.close()
    code = ("from database import *; "
            "m = SessionLocal().query(ChatMessage).one(); print(m.content, m.sources)")
    for _ in range(2):  # the second start must not try to add the columns again
        result = subprocess.run(
            [sys.executable, "-c", code], cwd=Path(config.BASE_DIR) / "backend",
            env={**os.environ, "DATA_DIR": str(tmp_path)}, capture_output=True, text=True, check=False,
        )
        assert result.stdout.strip() == "old message None", result.stderr


def test_overview_is_written_once_and_kept(client, new_client, model):
    doc_id = upload(client).json()["doc_id"]
    model.script({"summary": "How cells get energy.", "questions": ["What makes ATP?", " "]})
    for _ in range(2):  # the second time must not call the model
        reply = client.post(f"/api/documents/{doc_id}/overview").json()
        assert reply == {"summary": "How cells get energy.", "questions": ["What makes ATP?"]}
    assert "Mitochondria make ATP." in model.prompts[0]
    assert client.get("/api/documents").json()[0]["summary"] == "How cells get energy."
    assert new_client().post(f"/api/documents/{doc_id}/overview").status_code == 404

    other = upload(client, "b.txt").json()["doc_id"]
    model.script("no json", "no json")
    assert client.post(f"/api/documents/{other}/overview").status_code == 502


def test_followups_are_saved_with_the_answer(client, model):
    upload(client)
    session = new_session(client)
    model.script(*ANSWER[:3], {"unsupported": [], "followups": ["What uses ATP?"]})
    body = client.post("/api/query", json={"question": "What?", "session_id": session}).json()
    assert body["followups"] == ["What uses ATP?"]
    messages = client.get(f"/api/sessions/{session}/messages").json()
    assert messages[1]["followups"] == ["What uses ATP?"]


def test_csv_rows_can_be_calculated_and_are_deleted_with_the_file(client, model):
    doc_id = upload(client, "s.csv", b"Item,Price\nPen,2\nBook,5\n").json()["doc_id"]
    model.script(
        {"route": "table"}, {"sql": 'SELECT SUM("Price") AS total FROM t1'}, "7 [1].", {"unsupported": []},
    )
    body = {"question": "Total?", "session_id": new_session(client)}
    assert "total\n7" in client.post("/api/query", json=body).json()["sources"][0]["snippet"]
    client.delete(f"/api/documents/{doc_id}")
    with SessionLocal() as db:
        assert db.get(DocumentTable, doc_id) is None


def memories(client):
    user_id = client.get("/api/auth/me").json()["id"]
    with SessionLocal() as db:
        return [m["text"] for m in get_memories(str(user_id), db)]


def test_memories_last_across_chats_until_replaced_or_forgotten(client, new_client, model):
    def say(text, *replies):
        model.script(*replies)
        body = {"question": text, "session_id": new_session(client)}
        return client.post("/api/query", json=body).json()

    upload(client)
    reply = say("Always answer in Hindi",
                {"route": "chat", "remember": ["Wants answers in Hindi", " "]}, "I will.")
    assert reply["steps"][1]["detail"] == "Wants answers in Hindi"
    assert "- Wants answers in Hindi" in model.prompts[1]  # so the reply can confirm it

    say("What?", *ANSWER)  # a different chat
    assert "- Wants answers in Hindi" in model.prompts[2]
    say("English from now on",
        {"route": "chat", "remember": ["Wants answers in English"], "forget": [1, 9]}, "Sure.")
    assert memories(client) == ["Wants answers in English"]
    assert memories(new_client()) == []
    say("Forget that", {"route": "chat", "forget": [1]}, "Done.")
    assert memories(client) == []


def test_only_the_newest_memories_are_kept(client, model, monkeypatch):
    monkeypatch.setattr(config, "MAX_MEMORIES", 2)
    session = new_session(client)
    for remember in (["a", "b"], ["c", "C", "B"]):
        model.script({"route": "chat", "remember": remember}, "Ok.")
        client.post("/api/query", json={"question": "?", "session_id": session})
    assert memories(client) == ["c", "C"]


def card(number, passage=1):
    return {"question": f"Q{number}?", "answer": f"A{number}", "passage": passage}


def test_study_round_marks_answers_and_brings_back_what_was_missed(client, new_client, model):
    assert client.post("/api/study/rounds", json={}).status_code == 400  # no documents yet
    doc_id = upload(client).json()["doc_id"]
    model.script({"cards": [card(1), card(2), card(3, passage=9), card(4), card(5), card(6), card(7)]})
    cards = client.post("/api/study/rounds", json={"doc_ids": [doc_id]}).json()["cards"]
    assert [c["question"] for c in cards] == ["Q1?", "Q2?", "Q4?", "Q5?", "Q6?"]  # 9 does not exist
    assert "answer" not in cards[0] and cards[0]["review"] is False

    def answer(number, text, **options):
        url = f"/api/study/cards/{cards[number]['id']}/answer"
        return client.post(url, json={"answer": text, **options}).json()

    model.script({"result": "right", "feedback": "Yes."}, {"result": "right", "feedback": "Better."})
    assert answer(0, "ATP")["result"] == "right"
    missed = answer(1, " ")  # "I don't know" needs no model
    assert (missed["result"], missed["answer"], missed["passage"]) == ("wrong", "A2", "Mitochondria make ATP.")
    assert answer(1, "ATP", practice=True)["result"] == "right"
    assert client.get("/api/study").json() == {"right": 1, "review": 1}

    # The next round starts with the missed one, then the three never answered, then a new one.
    model.script({"cards": [card(1), card(8)]})
    again = client.post("/api/study/rounds", json={}).json()["cards"]
    assert [c["question"] for c in again] == ["Q2?", "Q4?", "Q5?", "Q6?", "Q8?"]
    assert [c["review"] for c in again] == [True, False, False, False, False]

    url = f"/api/study/cards/{cards[0]['id']}/answer"
    assert new_client().post(url, json={"answer": "x"}).status_code == 404
    client.delete(f"/api/documents/{doc_id}")
    assert client.get("/api/study").json() == {"right": 0, "review": 0}


def test_the_stronger_model_takes_over_when_the_fast_one_reaches_its_limit(client, model):
    upload(client)
    response = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    limit = groq.RateLimitError("limit", response=response, body=None)
    plan, grade, *rest = ANSWER
    model.script(limit, plan, limit, grade, *rest)
    body = {"question": "What?", "session_id": new_session(client)}
    assert client.post("/api/query", json=body).json()["answer"] == "They make ATP [1]."


@pytest.mark.parametrize("error, status, words", [
    (model_errors.ModelRateLimitError("429"), 429, "rate limit"),
    (model_errors.ModelInvalidRequestError("400 API key not valid"), 503, "GOOGLE_API_KEY"),
    (model_errors.ModelPermissionDeniedError("403"), 503, "GOOGLE_API_KEY"),
    (model_errors.ModelNotFoundError("404"), 503, "LLM_MODEL"),
    (model_errors.ModelTimeoutError("slow"), 502, "unavailable"),
])
def test_gemini_errors_are_explained(error, status, words):
    code, message = describe_error(error)
    assert code == status and words in message


def test_a_google_key_selects_gemini():
    code = ("from agent import llm; a, b = llm.get_llm(), llm.get_llm(True); "
            "print(type(a).__name__, a.model, a.thinking_level, b.thinking_level)")
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(config.BASE_DIR) / "backend",
        env={**os.environ, "GOOGLE_API_KEY": "test"}, capture_output=True, text=True, check=False,
    )
    assert result.stdout.split() == [
        "ChatGoogleGenerativeAI", "gemini-3.5-flash-lite", "medium", "minimal",
    ], result.stderr
