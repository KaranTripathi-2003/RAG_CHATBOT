"""LLM access: one strong model for answers, one fast model for decisions."""
import json
import logging
from functools import lru_cache
from typing import TypeVar

import groq
from langchain_core.language_models import BaseChatModel
from langchain_groq import ChatGroq
from pydantic import BaseModel, ValidationError

from config import FAST_LLM_MODEL, GROQ_API_KEY, LLM_MODEL

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@lru_cache(maxsize=2)
def get_llm(fast: bool = False) -> BaseChatModel:
    model = FAST_LLM_MODEL if fast else LLM_MODEL
    options = {}
    if "gpt-oss" in model:
        options["reasoning_effort"] = "low" if fast else "medium"
    # Free accounts allow few requests a minute. Each retry waits as long as Groq asks it to.
    return ChatGroq(
        model=model, api_key=GROQ_API_KEY, temperature=0, timeout=60, max_retries=6, **options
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
        try:
            reply = get_llm(fast).invoke(prompt)
        except groq.RateLimitError:
            if not fast:
                raise
            # Groq counts each model separately, so the other one may still have requests left.
            logger.warning("The fast model reached its rate limit, so using the stronger one")
            fast = False
            reply = get_llm(fast).invoke(prompt)
        if result := parse_json(reply.text, schema):
            return result
    return None
