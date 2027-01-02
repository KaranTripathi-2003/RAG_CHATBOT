"""Application settings, read from environment variables or a .env file."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR") or BASE_DIR / "data").resolve()
UPLOAD_DIR = str(DATA_DIR / "uploads")
CHROMA_DIR = str(DATA_DIR / "chroma_db")
DATABASE_URL = f"sqlite:///{(DATA_DIR / 'database.db').as_posix()}"
FRONTEND_DIST = str(BASE_DIR / "frontend" / "dist")
os.makedirs(UPLOAD_DIR, exist_ok=True)


def _load_secret_key() -> str:
    """Use SECRET_KEY if set, otherwise a random key generated once per install."""
    if key := os.getenv("SECRET_KEY"):
        return key
    path = DATA_DIR / ".secret_key"
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(secrets.token_hex(32))
        os.chmod(path, 0o600)
    except FileExistsError:
        pass
    return path.read_text(encoding="utf-8").strip()


def _flag(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    return int(os.getenv(name) or default)


# Auth
SECRET_KEY = _load_secret_key()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = _int("ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 24 * 7)
CORS_ORIGINS = [
    o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()
]

# Models. A Google key selects Gemini, and without one Groq is used.
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
PROVIDER = "gemini" if GOOGLE_API_KEY else "groq"
LLM_API_KEY = GOOGLE_API_KEY or GROQ_API_KEY
# Flash-Lite for both by default: free accounts get far fewer requests on the larger Flash models.
_STRONG, _FAST = {
    "gemini": ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite"),
    "groq": ("openai/gpt-oss-120b", "openai/gpt-oss-20b"),
}[PROVIDER]
LLM_MODEL = os.getenv("LLM_MODEL") or _STRONG  # writes and checks answers
FAST_LLM_MODEL = os.getenv("FAST_LLM_MODEL") or _FAST  # plans, grades, rewrites searches
EMBED_MODEL = os.getenv("EMBED_MODEL", "all-MiniLM-L6-v2")

# Ingestion
CHUNK_SIZE = _int("CHUNK_SIZE", 800)
CHUNK_OVERLAP = _int("CHUNK_OVERLAP", 100)
MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 25)

# Agent
RETRIEVAL_K = _int("RETRIEVAL_K", 6)  # chunks kept per search query
MAX_CONTEXT_CHUNKS = _int("MAX_CONTEXT_CHUNKS", 10)
MAX_SUMMARY_CHUNKS = _int("MAX_SUMMARY_CHUNKS", 24)
MAX_REWRITES = _int("MAX_REWRITES", 2)
MAX_REGENERATIONS = _int("MAX_REGENERATIONS", 1)
MAX_RESEARCH_QUESTIONS = _int("MAX_RESEARCH_QUESTIONS", 4)  # deep research, before filling gaps
MAX_RESEARCH_CHUNKS = _int("MAX_RESEARCH_CHUNKS", 18)
STUDY_ROUND = _int("STUDY_ROUND", 5)  # questions in a quiz round
MAX_MEMORIES = _int("MAX_MEMORIES", 30)
HISTORY_MESSAGES = _int("HISTORY_MESSAGES", 8)
WEB_SEARCH_ENABLED = _flag("WEB_SEARCH_ENABLED", True)
