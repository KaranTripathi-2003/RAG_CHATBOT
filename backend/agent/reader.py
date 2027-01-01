"""Introduces a new document, so the user knows what is in it and what to ask."""
from langchain_core.documents import Document
from pydantic import BaseModel, Field

from agent import llm, prompts
from rag.store import sample

OVERVIEW_CHUNKS = 12


class Overview(BaseModel):
    summary: str = Field(min_length=1)
    questions: list[str] = Field(default_factory=list)


def write_overview(chunks: list[Document]) -> Overview | None:
    result = llm.decide(prompts.overview(sample(chunks, OVERVIEW_CHUNKS)), Overview)
    if result:
        result.questions = [q.strip() for q in result.questions if q.strip()][:3]
    return result
