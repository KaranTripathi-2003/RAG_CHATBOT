import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

UPLOAD_DIR = str(BASE_DIR / "data" / "uploads")
CHROMA_DIR = str(BASE_DIR / "data" / "chroma_db")
DATABASE_URL = f"sqlite:///{BASE_DIR}/data/database.db"

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(os.path.join(BASE_DIR, "data"), exist_ok=True)

SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")

EMBED_MODEL = "all-MiniLM-L6-v2"
LLM_MODEL = "llama-3.1-8b-instant"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 100