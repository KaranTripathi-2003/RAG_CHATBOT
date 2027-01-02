"""LLM access: one strong model for answers, one fast model for decisions."""
import json
import logging
from functools import lru_cache
from typing import TypeVar

import groq
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel, ValidationError

from config import FAST_LLM_MODEL, LLM_API_KEY, LLM_MODEL, PROVIDER

logger = logging.getLogger(__name__)
RATE_LIMITS = (groq.RateLimitError, ModelRateLimitError)
T = TypeVar("T", bound=BaseModel)


@lru_cache(maxsize=2)
def get_llm(fast: bool = False) -> BaseChatModel:
    model = FAST_LLM_MODEL if fast else LLM_MODEL
    if PROVIDER == "gemini":
        options = {}
        if model.startswith("gemini-3"):  # think briefly for decisions, more for answers
            lowest = "minimal" if "lite" in model else "low"
            options["thinking_level"] = lowest if fast else "medium"
        # Temperature is left alone, as Google advises for these models.
        return ChatGoogleGenerativeAI(
            model=model, api_key=LLM_API_KEY, timeout=60, max_retries=6, **options
        )
    options = {}
    if "gpt-oss" in model:
        options["reasoning_effort"] = "low" if fast else "medium"
    # Free accounts allow few requests a minute. Each retry waits as long as Groq asks it to.
    return ChatGroq(
        model=model, api_key=LLM_API_KEY, temperature=0, timeout=60, max_retries=6, **options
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
        except RATE_LIMITS:
            if not fast or FAST_LLM_MODEL == LLM_MODEL:
                raise
            # Each model is counted separately, so the other one may still have requests left.
            logger.warning("The fast model reached its rate limit, so using the stronger one")
            fast = False
            reply = get_llm(fast).invoke(prompt)
        if result := parse_json(reply.text, schema):
            return result
    return None
