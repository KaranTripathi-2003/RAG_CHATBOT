import json
import logging
import os
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager

import groq
import requests
from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from langchain_core import exceptions as model_errors
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from agent import quiz
from agent.graph import run_agent
from agent.reader import write_overview
from auth import (
    MAX_PASSWORD_BYTES,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from database import (
    ChatMessage,
    ChatSession,
    Document,
    DocumentTable,
    Memory,
    SessionLocal,
    StudyCard,
    User,
    get_db,
    utcnow,
)
from rag.chunker import split_documents
from rag.loader import LOADERS, load_document, load_from_url, read_text
from rag.store import delete_chunks, get_chunks, get_vector_store, source_name, store_chunks
from rag.tables import read_csv

logger = logging.getLogger(__name__)


def load_model() -> None:
    try:
        get_vector_store()
    except Exception:  # the next upload or question tries again and reports it
        logger.exception("Could not load the embedding model")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Loading takes a while, so start now instead of making the first upload wait for it.
    threading.Thread(target=load_model, daemon=True).start()
    yield


app = FastAPI(title="Ask My Notes API", version="3.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"]
)
router = APIRouter(prefix="/api")


# ── Schemas ──────────────────────────────────────────────────────────────────


class SignupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(min_length=8)

    @field_validator("password")
    @classmethod
    def fits_bcrypt(cls, value: str) -> str:
        if len(value.encode()) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
        return value


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    session_id: str
    doc_ids: list[str] | None = None  # limit the search to these documents
    allow_web: bool = False  # let the agent send the question to a web search engine
    deep: bool = False  # research in several steps and write a report


class QueryResponse(BaseModel):
    answer: str
    session_id: str
    sources: list[dict]
    steps: list[dict]
    grounded: str
    followups: list[str]


class IngestResponse(BaseModel):
    doc_id: str
    name: str
    chunks: int
    message: str


class RoundRequest(BaseModel):
    doc_ids: list[str] | None = None  # None quizzes on everything


class StudyAnswer(BaseModel):
    answer: str = Field(default="", max_length=2000)  # empty means "I don't know"
    practice: bool = False  # a second try in the same round, which does not change the result


class URLIngestRequest(BaseModel):
    url: str


# ── Auth ─────────────────────────────────────────────────────────────────────


@router.post("/auth/signup", response_model=TokenResponse)
def signup(request: SignupRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == request.username).first():
        raise HTTPException(400, "Username already exists")
    if db.query(User).filter(User.email == request.email).first():
        raise HTTPException(400, "Email already exists")
    user = User(
        username=request.username,
        email=request.email,
        hashed_password=hash_password(request.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:  # someone else took the name between the check and the insert
        raise HTTPException(400, "Username or email already exists")
    return TokenResponse(access_token=create_access_token(user.id))


@router.post("/auth/login", response_model=TokenResponse)
def login(request: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == request.username).first()
    if not user or not verify_password(request.password, user.hashed_password):
        raise HTTPException(401, "Invalid credentials")
    return TokenResponse(access_token=create_access_token(user.id))


@router.get("/auth/me")
def get_me(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    user = db.get(User, int(user_id))
    if not user:
        raise HTTPException(401, "User not found")
    return {"id": user.id, "username": user.username, "email": user.email}


# ── Documents ────────────────────────────────────────────────────────────────


def index_document(
    load, kind: str, user_id: str, db: Session, load_table=lambda: None
) -> IngestResponse:
    """Load, chunk and store one document, turning bad input into a clear 400."""
    try:
        pages = load()
        table = load_table()
    except (ValueError, requests.RequestException) as error:
        raise HTTPException(400, str(error))
    except Exception:  # parsers raise many different errors on damaged files
        logger.exception("Could not read document")
        raise HTTPException(400, "This file could not be read. It may be damaged or encrypted.")

    chunks = split_documents(pages)
    doc_id = uuid.uuid4().hex
    name = pages[0].metadata["source"]
    store_chunks(chunks, doc_id, user_id)
    db.add(Document(doc_id=doc_id, user_id=int(user_id), name=name, kind=kind, chunks=len(chunks)))
    if table:
        columns, rows = table
        db.add(DocumentTable(doc_id=doc_id, columns=columns, rows=rows))
    db.commit()
    return IngestResponse(doc_id=doc_id, name=name, chunks=len(chunks), message=f"Indexed {name}")


@router.post("/ingest", response_model=IngestResponse)
def ingest(
    file: UploadFile = File(...),
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    name = os.path.basename((file.filename or "").replace("\\", "/"))
    ext = os.path.splitext(name)[1].lower()
    if ext not in LOADERS:
        raise HTTPException(400, f"Unsupported format. Allowed: {', '.join(LOADERS)}")
    if (file.size or 0) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Files can be at most {config.MAX_UPLOAD_MB} MB")

    # The path never includes the user's filename, which could point outside the folder.
    path = os.path.join(config.UPLOAD_DIR, f"{uuid.uuid4().hex}{ext}")
    try:
        with open(path, "wb") as f:
            f.write(file.file.read())
        return index_document(
            lambda: load_document(path, name), "file", user_id, db,
            lambda: read_csv(read_text(path)) if ext == ".csv" else None,
        )
    finally:
        if os.path.exists(path):
            os.remove(path)


@router.post("/ingest/url", response_model=IngestResponse)
def ingest_url(
    request: URLIngestRequest,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return index_document(lambda: load_from_url(request.url.strip()), "url", user_id, db)


@router.get("/documents")
def list_documents(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    docs = (
        db.query(Document).filter(Document.user_id == int(user_id))
        .order_by(Document.id.desc()).all()
    )
    return [
        {
            "doc_id": d.doc_id, "name": d.name, "kind": d.kind,
            "chunks": d.chunks, "created_at": d.created_at,
            "summary": d.summary, "questions": d.questions or [],
        }
        for d in docs
    ]


def get_document(doc_id: str, user_id: str, db: Session) -> Document:
    doc = db.query(Document).filter(
        Document.doc_id == doc_id, Document.user_id == int(user_id)
    ).first()
    if not doc:
        raise HTTPException(404, "Document not found")
    return doc


@router.post("/documents/{doc_id}/overview")
def document_overview(
    doc_id: str, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)
):
    """A short summary and questions to ask. Written once, then read from the database."""
    doc = get_document(doc_id, user_id, db)
    if not doc.summary:
        check_model()
        db.rollback()  # do not hold a read transaction open while the model works
        try:
            overview = write_overview(get_chunks(user_id, [doc_id]))
        except Exception as error:
            raise HTTPException(*describe_error(error))
        if not overview:
            raise HTTPException(502, "The overview could not be written. Try again.")
        doc = get_document(doc_id, user_id, db)  # it may have been deleted meanwhile
        doc.summary, doc.questions = overview.summary, overview.questions
        db.commit()
    return {"summary": doc.summary, "questions": doc.questions or []}


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: str, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = get_document(doc_id, user_id, db)
    delete_chunks(doc_id, user_id)
    db.query(DocumentTable).filter(DocumentTable.doc_id == doc_id).delete()
    db.query(StudyCard).filter(StudyCard.doc_id == doc_id).delete()
    db.delete(doc)
    db.commit()
    return {"message": "Document deleted"}


# ── Chat sessions ────────────────────────────────────────────────────────────


def get_session(session_id: str, user_id: str, db: Session) -> ChatSession:
    session = db.query(ChatSession).filter(
        ChatSession.session_id == session_id, ChatSession.user_id == int(user_id)
    ).first()
    if not session:
        raise HTTPException(404, "Session not found")
    return session


@router.post("/sessions/create")
def create_session(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    session = ChatSession(session_id=uuid.uuid4().hex, user_id=int(user_id))
    db.add(session)
    db.commit()
    return {"session_id": session.session_id, "title": session.title}


@router.get("/sessions")
def list_sessions(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    sessions = (
        db.query(ChatSession).filter(ChatSession.user_id == int(user_id))
        .order_by(ChatSession.id.desc()).all()
    )
    return [
        {"session_id": s.session_id, "title": s.title, "created_at": s.created_at}
        for s in sessions
    ]


@router.get("/sessions/{session_id}/messages")
def get_session_messages(
    session_id: str, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)
):
    return [
        {
            "role": m.role, "content": m.content, "sources": m.sources or [],
            "steps": m.steps or [], "grounded": m.grounded, "followups": m.followups or [],
            "timestamp": m.timestamp,
        }
        for m in get_session(session_id, user_id, db).messages
    ]


@router.delete("/sessions/{session_id}")
def delete_session(
    session_id: str, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)
):
    db.delete(get_session(session_id, user_id, db))
    db.commit()
    return {"message": "Session deleted"}


# ── Memory: managed by talking to the assistant ──────────────────────────────


def get_memories(user_id: str, db: Session) -> list[dict]:
    """Oldest first."""
    memories = db.query(Memory).filter(Memory.user_id == int(user_id)).order_by(Memory.id)
    return [{"id": m.id, "text": m.text} for m in memories]


# ── Study mode ───────────────────────────────────────────────────────────────


@router.get("/study")
def study_progress(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    cards = db.query(StudyCard).filter(StudyCard.user_id == int(user_id))
    return {
        "right": cards.filter(StudyCard.result == "right").count(),
        "review": cards.filter(StudyCard.result.in_(["partly", "wrong"])).count(),
    }


@router.post("/study/rounds")
def start_round(
    request: RoundRequest, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)
):
    """A round of questions: some the user missed before, then new ones."""
    def find_cards():
        cards = db.query(StudyCard).filter(StudyCard.user_id == int(user_id))
        return cards.filter(StudyCard.doc_id.in_(request.doc_ids)) if request.doc_ids else cards

    def describe(card: StudyCard) -> dict:
        return {
            "id": card.id, "question": card.question, "source": card.source,
            "review": card.result is not None,
        }

    size = config.STUDY_ROUND
    missed = find_cards().filter(StudyCard.result.in_(["partly", "wrong"]))
    # Missed ones fill at most half the round, longest ago first, so there is always something new.
    chosen = missed.order_by(StudyCard.answered_at).limit(size // 2 + 1).all()
    # Questions written for a round that was never finished are still new to the user.
    unused = find_cards().filter(StudyCard.result.is_(None)).order_by(StudyCard.id)
    chosen += unused.limit(size - len(chosen)).all()
    round_ = [describe(c) for c in chosen]
    if len(round_) == size:
        return {"cards": round_}

    seen = find_cards().order_by(StudyCard.id.desc()).all()
    used, asked = {c.chunk_id for c in seen}, [c.question for c in seen[:30]]
    db.rollback()  # do not hold a read transaction open while the model works
    chunks = get_chunks(user_id, request.doc_ids)
    if not chunks:
        raise HTTPException(400, "Add a document first.")
    check_model()
    try:
        written = quiz.write_cards(chunks, used, asked, size - len(round_))
    except Exception as error:
        raise HTTPException(*describe_error(error))
    new = [
        StudyCard(
            user_id=int(user_id), doc_id=chunk.metadata["doc_id"], chunk_id=chunk.id,
            question=card.question, answer=card.answer, source=source_name(chunk),
            page=chunk.metadata.get("page"), passage=chunk.page_content,
        )
        for card, chunk in written
    ]
    db.add_all(new)
    db.commit()
    round_ += [describe(c) for c in new]
    if not round_:
        raise HTTPException(502, "No questions could be written from this. Try another document.")
    return {"cards": round_}


@router.post("/study/cards/{card_id}/answer")
def mark_answer(
    card_id: int, request: StudyAnswer,
    user_id: str = Depends(get_current_user), db: Session = Depends(get_db),
):
    def find_card() -> StudyCard:
        card = db.get(StudyCard, card_id)
        if not card or card.user_id != int(user_id):
            raise HTTPException(404, "Question not found")
        return card

    card = find_card()
    marked = quiz.Mark(result="wrong", feedback="")
    if reply := request.answer.strip():
        check_model()
        args = (card.question, card.answer, card.passage, reply, get_memories(user_id, db))
        db.rollback()  # do not hold a read transaction open while the model works
        try:
            marked = quiz.mark(*args)
        except Exception as error:
            raise HTTPException(*describe_error(error))
        if not marked:
            raise HTTPException(502, "The answer could not be marked. Try again.")
        card = find_card()  # its document may have been deleted meanwhile
    if not request.practice:
        card.result, card.answered_at = marked.result, utcnow()
        db.commit()
    return {
        "result": marked.result, "feedback": marked.feedback, "answer": card.answer,
        "passage": card.passage, "page": card.page,
    }


# ── Questions ────────────────────────────────────────────────────────────────


def update_memories(user_id: str, remember: list[str], forget: list[int], db: Session) -> None:
    mine = db.query(Memory).filter(Memory.user_id == int(user_id))
    mine.filter(Memory.id.in_(forget)).delete()
    db.add_all(Memory(user_id=int(user_id), text=text) for text in remember)
    db.flush()
    # Every memory goes into every prompt, so let the oldest go once there are many.
    for old in mine.order_by(Memory.id.desc()).offset(config.MAX_MEMORIES):
        db.delete(old)


def answer_events(request: QueryRequest, user_id: str) -> Iterator[dict]:
    """Run the agent and save the exchange once it has succeeded.

    Opens its own database session because a streamed response outlives the request handler.
    """
    with SessionLocal() as db:
        session = get_session(request.session_id, user_id, db)
        history = [
            {"role": m.role, "content": m.content}
            for m in session.messages[-config.HISTORY_MESSAGES:]
        ]
        docs = db.query(Document).filter(Document.user_id == int(user_id))
        if request.doc_ids:
            docs = docs.filter(Document.doc_id.in_(request.doc_ids))
        library = [{"doc_id": d.doc_id, "name": d.name} for d in docs]
        ids = [d["doc_id"] for d in library]
        columns = dict(
            db.query(DocumentTable.doc_id, DocumentTable.columns)
            .filter(DocumentTable.doc_id.in_(ids)).tuples()
        )
        for d in library:
            d["columns"] = columns.get(d["doc_id"])
        memories = get_memories(user_id, db)
        db.rollback()  # do not hold a read transaction open while the model works

        for event in run_agent(
            request.question, user_id, library, history, request.doc_ids, request.allow_web,
            request.deep, memories,
        ):
            if event["type"] == "final":
                session = get_session(request.session_id, user_id, db)
                if session.title == "New Chat":
                    title = " ".join(request.question.split())
                    session.title = title[:50] + ("..." if len(title) > 50 else "")
                session.messages += [
                    ChatMessage(role="user", content=request.question),
                    ChatMessage(
                        role="assistant", content=event["answer"], sources=event["sources"],
                        steps=event["steps"], grounded=event["grounded"],
                        followups=event["followups"],
                    ),
                ]
                update_memories(user_id, event.pop("remember"), event.pop("forget"), db)
                db.commit()
            yield event


def describe_error(error: Exception) -> tuple[int, str]:
    """A status code and a message that is safe to show. Details go to the log."""
    if isinstance(error, HTTPException):
        return error.status_code, error.detail
    logger.error("Query failed", exc_info=error)
    # Google reports a wrong key as an invalid request, so its wording has to be checked.
    if isinstance(error, (
        model_errors.ModelAuthenticationError, model_errors.ModelPermissionDeniedError,
    )) or (isinstance(error, model_errors.ModelInvalidRequestError) and "API key" in str(error)):
        return 503, "The server's GOOGLE_API_KEY was rejected by Google."
    if isinstance(error, model_errors.ModelNotFoundError):
        return 503, "Google does not offer the model set on the server. Check LLM_MODEL."
    if isinstance(error, model_errors.ModelRateLimitError):
        return 429, (
            "The Gemini rate limit was reached. Try again in a minute. If it keeps happening, "
            "today's free requests are used up."
        )
    if isinstance(error, model_errors.ModelError):
        return 502, "The language model is unavailable right now. Try again shortly."
    if isinstance(error, groq.AuthenticationError):
        return 503, "The server's GROQ_API_KEY was rejected by Groq."
    if isinstance(error, groq.RateLimitError):
        wait = re.search(r"try again in ((?:\d+h)?(?:\d+m)?)", str(error))  # skips mere seconds
        return 429, f"The Groq rate limit was reached. Try again in {(wait and wait[1]) or '1m'}."
    if isinstance(error, groq.APIError):
        return 502, "The language model is unavailable right now. Try again shortly."
    return 500, "Something went wrong. Try again."


def check_model() -> None:
    if not config.LLM_API_KEY:
        raise HTTPException(503, "No GOOGLE_API_KEY or GROQ_API_KEY is set on the server. See the README.")


def check_query(request: QueryRequest, user_id: str, db: Session) -> None:
    get_session(request.session_id, user_id, db)
    check_model()


@router.post("/query", response_model=QueryResponse)
def query(
    request: QueryRequest,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    check_query(request, user_id, db)
    try:
        final = next(e for e in answer_events(request, user_id) if e["type"] == "final")
    except Exception as error:
        raise HTTPException(*describe_error(error))
    return QueryResponse(session_id=request.session_id, **final)


@router.post("/query/stream")
def query_stream(
    request: QueryRequest,
    user_id: str = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Answer as server-sent events, so the UI can show steps and text as they happen."""
    check_query(request, user_id, db)

    def events() -> Iterator[str]:
        try:
            for event in answer_events(request, user_id):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as error:  # headers are already sent, so report it in the stream
            yield f"data: {json.dumps({'type': 'error', 'message': describe_error(error)[1]})}\n\n"

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@router.get("/health")
def health():
    return {
        "status": "ok",
        "llm_configured": bool(config.LLM_API_KEY),
        "web_search": config.WEB_SEARCH_ENABLED,
        "max_upload_mb": config.MAX_UPLOAD_MB,
    }


app.include_router(router)

# In production the built React app is served from here too, so one process runs everything.
# This must come last: "/" matches every path the API did not.
if os.path.isdir(config.FRONTEND_DIST):
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
