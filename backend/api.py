import os
import uuid
import shutil
from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth import hash_password, verify_password, create_access_token, get_current_user
from database import get_db, User, ChatSession, ChatMessage
from rag.loader import load_document, load_from_url
from rag.chunker import split_documents
from rag.embedder import store_chunks
from rag.chain import ask
from config import UPLOAD_DIR

app = FastAPI(title="Ask My Notes API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

os.makedirs(UPLOAD_DIR, exist_ok=True)


class SignupRequest(BaseModel):
    username: str
    email: str
    password: str

class LoginRequest(BaseModel):
    username: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

class QueryRequest(BaseModel):
    question: str
    session_id: str

class QueryResponse(BaseModel):
    answer: str
    session_id: str

class IngestResponse(BaseModel):
    filename: str
    pages: int
    chunks: int
    message: str

class URLIngestRequest(BaseModel):
    url: str


@app.post("/auth/signup", response_model=TokenResponse)
def signup(request: SignupRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == request.username).first():
        raise HTTPException(400, "Username already exists")
    if db.query(User).filter(User.email == request.email).first():
        raise HTTPException(400, "Email already exists")
    
    user = User(
        username=request.username,
        email=request.email,
        hashed_password=hash_password(request.password)
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    
    token = create_access_token(data={"sub": str(user.id)})
    return TokenResponse(access_token=token)


@app.post("/auth/login", response_model=TokenResponse)
def login(request: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == request.username).first()
    if not user or not verify_password(request.password, user.hashed_password):
        raise HTTPException(401, "Invalid credentials")
    
    token = create_access_token(data={"sub": str(user.id)})
    return TokenResponse(access_token=token)


@app.get("/auth/me")
def get_me(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user:
        raise HTTPException(404, "User not found")
    return {"id": user.id, "username": user.username, "email": user.email}


@app.post("/ingest", response_model=IngestResponse)
async def ingest(file: UploadFile = File(...), user_id: str = Depends(get_current_user)):
    allowed_exts = [".pdf", ".docx", ".txt", ".csv"]
    ext = os.path.splitext(file.filename)[1].lower()
    
    if ext not in allowed_exts:
        raise HTTPException(400, f"Unsupported format. Allowed: {allowed_exts}")
    
    doc_id = uuid.uuid4().hex
    tmp_path = os.path.join(UPLOAD_DIR, f"{doc_id}_{file.filename}")
    
    with open(tmp_path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    
    try:
        pages = load_document(tmp_path)
        chunks = split_documents(pages)
        
        for chunk in chunks:
            chunk.metadata["user_id"] = user_id
        
        store_chunks(chunks, doc_id)
    except Exception as e:
        os.remove(tmp_path)
        raise HTTPException(500, str(e))
    
    return IngestResponse(
        filename=file.filename,
        pages=len(pages),
        chunks=len(chunks),
        message=f"Indexed {file.filename}"
    )


@app.post("/ingest/url")
def ingest_url(request: URLIngestRequest, user_id: str = Depends(get_current_user)):
    try:
        docs = load_from_url(request.url)
        chunks = split_documents(docs)
        
        for chunk in chunks:
            chunk.metadata["user_id"] = user_id
        
        doc_id = uuid.uuid4().hex
        store_chunks(chunks, doc_id)
        
        return {"url": request.url, "chunks": len(chunks), "message": f"Indexed {request.url}"}
    except Exception as e:
        raise HTTPException(500, str(e))


@app.post("/sessions/create")
def create_session(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    session = ChatSession(
        session_id=uuid.uuid4().hex,
        user_id=int(user_id),
        title="New Chat"
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"session_id": session.session_id, "title": session.title}


@app.get("/sessions")
def list_sessions(user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    sessions = db.query(ChatSession).filter(
        ChatSession.user_id == int(user_id)
    ).order_by(ChatSession.created_at.desc()).all()
    
    return [
        {
            "session_id": s.session_id,
            "title": s.title,
            "created_at": s.created_at,
            "message_count": len(s.messages)
        }
        for s in sessions
    ]


@app.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    session = db.query(ChatSession).filter(
        ChatSession.session_id == session_id,
        ChatSession.user_id == int(user_id)
    ).first()
    
    if not session:
        raise HTTPException(404, "Session not found")
    
    return [{"role": m.role, "content": m.content, "timestamp": m.timestamp} for m in session.messages]


@app.delete("/sessions/{session_id}")
def delete_session(session_id: str, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    session = db.query(ChatSession).filter(
        ChatSession.session_id == session_id,
        ChatSession.user_id == int(user_id)
    ).first()
    
    if not session:
        raise HTTPException(404, "Session not found")
    
    db.delete(session)
    db.commit()
    return {"message": "Session deleted"}


@app.post("/query", response_model=QueryResponse)
def query(request: QueryRequest, user_id: str = Depends(get_current_user), db: Session = Depends(get_db)):
    session = db.query(ChatSession).filter(
        ChatSession.session_id == request.session_id,
        ChatSession.user_id == int(user_id)
    ).first()
    
    if not session:
        raise HTTPException(404, "Session not found")
    
    user_msg = ChatMessage(session_id=session.id, role="user", content=request.question)
    db.add(user_msg)
    db.commit()
    
    try:
        answer = ask(request.question, user_id=user_id)
    except Exception as e:
        raise HTTPException(500, str(e))
    
    assistant_msg = ChatMessage(session_id=session.id, role="assistant", content=answer)
    db.add(assistant_msg)
    
    if session.title == "New Chat" and len(session.messages) == 1:
        session.title = request.question[:50] + ("..." if len(request.question) > 50 else "")
    
    db.commit()
    return QueryResponse(answer=answer, session_id=request.session_id)


@app.get("/health")
def health():
    return {"status": "ok"}