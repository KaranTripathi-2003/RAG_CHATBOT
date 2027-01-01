"""Study mode: writes questions about a document and marks the answers."""
import random
from typing import Literal

from langchain_core.documents import Document
from pydantic import BaseModel, Field

from agent import llm, prompts

MIN_PASSAGE = 120  # shorter ones, such as headings, rarely hold something worth asking
SPARE_PASSAGES = 3  # lets the model skip passages that make poor questions


class Card(BaseModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    passage: int


class Cards(BaseModel):
    cards: list[Card]


class Mark(BaseModel):
    result: Literal["right", "partly", "wrong"]
    feedback: str


def write_cards(
    chunks: list[Document], used: set[str], asked: list[str], count: int
) -> list[tuple[Card, Document]]:
    """New questions, each with the passage it came from. Prefers passages not asked about yet."""
    useful = [c for c in chunks if len(c.page_content) >= MIN_PASSAGE] or chunks
    fresh = [c for c in useful if c.id not in used] or useful
    passages = random.sample(fresh, min(count + SPARE_PASSAGES, len(fresh)))
    result = llm.decide(prompts.quiz(passages, asked, count), Cards)
    known = {q.casefold() for q in asked}
    return [
        (card, passages[card.passage - 1])
        for card in (result.cards if result else [])
        if 1 <= card.passage <= len(passages) and card.question.casefold() not in known
    ][:count]


def mark(question: str, answer: str, passage: str, reply: str, memories: list[dict]) -> Mark | None:
    return llm.decide(prompts.mark(question, answer, passage, reply, memories), Mark)
