"""Tests use a temporary data folder, a scripted LLM and simple embeddings. No network needed."""
import os
import re
import tempfile

# Must be set before any app module is imported, so tests never touch real data.
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ask-my-notes-test-")
os.environ["GROQ_API_KEY"] = "test-key"
# Empty values stop a real .env file from choosing the provider or model during tests.
os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"] = ""
os.environ["LLM_MODEL"] = os.environ["FAST_LLM_MODEL"] = ""
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough"
os.environ["WEB_SEARCH_ENABLED"] = "true"
os.environ["ANONYMIZED_TELEMETRY"] = "False"

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage, AIMessageChunk

from agent import llm
from api import app
from rag import store


class WordEmbeddings(Embeddings):
    """Hashes words into buckets, so texts that share words are close together."""

    def embed_query(self, text):
        vector = [0.01] * 64
        for word in re.findall(r"\w+", text.lower()):
            vector[sum(map(ord, word)) % 64] += 1.0
        return vector

    def embed_documents(self, texts):
        return [self.embed_query(t) for t in texts]


class ScriptedLLM:
    """Gives queued replies in order and records the prompts. An exception in the queue is raised."""

    def __init__(self):
        self.replies, self.prompts = [], []

    def script(self, *replies):
        self.replies = [json.dumps(r) if isinstance(r, dict) else r for r in replies]
        self.prompts = []

    def _next(self, prompt):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def invoke(self, prompt):
        return AIMessage(self._next(prompt))

    def stream(self, prompt):
        for part in re.findall(r"\S+\s*", self._next(prompt)):
            yield AIMessageChunk(part)


@pytest.fixture(autouse=True)
def fake_embeddings(monkeypatch):
    embeddings = WordEmbeddings()
    store._open_store.cache_clear()
    monkeypatch.setattr(store, "get_embeddings", lambda: embeddings)


@pytest.fixture
def model(monkeypatch):
    fake = ScriptedLLM()
    monkeypatch.setattr(llm, "get_llm", lambda fast=False: fake)
    yield fake
    assert not fake.replies, f"The agent made fewer LLM calls than expected: {fake.replies}"


@pytest.fixture
def new_client():
    """Makes clients that are each signed in as a new user."""

    def make() -> TestClient:
        client = TestClient(app)
        name = uuid.uuid4().hex[:12]
        body = {"username": name, "email": f"{name}@example.com", "password": "correct horse"}
        token = client.post("/api/auth/signup", json=body).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        return client

    return make


@pytest.fixture
def client(new_client):
    return new_client()
