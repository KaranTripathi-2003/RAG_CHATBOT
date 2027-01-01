"""LLM access: one strong model for answers, one fast model for decisions."""
import json
from functools import lru_cache
from typing import TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_groq import ChatGroq
from pydantic import BaseModel, ValidationError

from config import FAST_LLM_MODEL, GROQ_API_KEY, LLM_MODEL

T = TypeVar("T", bound=BaseModel)


@lru_cache(maxsize=2)
def get_llm(fast: bool = False) -> BaseChatModel:
    model = FAST_LLM_MODEL if fast else LLM_MODEL
    options = {}
    if "gpt-oss" in model:
        options["reasoning_effort"] = "low" if fast else "medium"
    return ChatGroq(
        model=model, api_key=GROQ_API_KEY, temperature=0, timeout=60, max_retries=3, **options
    )


def parse_json(text: str, schema: type[T]) -> T | None:
    """Validate the first JSON object found in the text. Returns None if there is none."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            return schema.model_validate(decoder.raw_decode(text[start:])[0])
        except (json.JSONDecodeError, ValidationError):
            start = text.find("{", start + 1)
    return None


def decide(prompt: str, schema: type[T], fast: bool = True) -> T | None:
    """Ask for a JSON decision, from the fast model unless told otherwise.

    Returns None when the model twice fails to give valid JSON, so each step can choose a safe
    fallback. API errors (bad key, rate limit) are raised.
    """
    for _ in range(2):
        if result := parse_json(get_llm(fast).invoke(prompt).text, schema):
            return result
    return None
