from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from config import DATABASE_URL

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


def utcnow() -> datetime:
    """Naive UTC, which is what SQLite stores."""
    return datetime.now(UTC).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    created_at = Column(DateTime, default=utcnow)
    sessions = relationship("ChatSession", back_populates="user")


class Document(Base):
    """A file or web page the user has indexed. Its chunks live in Chroma."""
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True, index=True)
    doc_id = Column(String, unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    name = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # "file" or "url"
    chunks = Column(Integer, default=0)
    summary = Column(Text)  # written by the model when first asked for
    questions = Column(JSON)  # suggested by the model
    created_at = Column(DateTime, default=utcnow)


class DocumentTable(Base):
    """The rows of a CSV document, kept so the agent can calculate over all of them."""
    __tablename__ = "document_tables"
    doc_id = Column(String, primary_key=True)
    columns = Column(JSON, nullable=False)
    rows = Column(JSON, nullable=False)


class Memory(Base):
    """A lasting preference or fact the user told the assistant."""
    __tablename__ = "memories"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    text = Column(String, nullable=False)
    created_at = Column(DateTime, default=utcnow)


class StudyCard(Base):
    """A quiz question, kept so the ones the user missed can come back."""
    __tablename__ = "study_cards"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=False)
    doc_id = Column(String, index=True, nullable=False)
    chunk_id = Column(String, nullable=False)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    source = Column(String, nullable=False)
    page = Column(Integer)
    passage = Column(Text, nullable=False)
    result = Column(String)  # "right", "partly" or "wrong", and empty until answered
    answered_at = Column(DateTime)


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"))
    title = Column(String, default="New Chat")
    created_at = Column(DateTime, default=utcnow)
    user = relationship("User", back_populates="sessions")
    messages = relationship(
        "ChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.id",
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("chat_sessions.id"))
    role = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    sources = Column(JSON)  # cited passages
    steps = Column(JSON)  # what the agent did
    grounded = Column(String)  # "yes", "no" or "unchecked"
    followups = Column(JSON)  # questions to suggest next
    timestamp = Column(DateTime, default=utcnow)
    session = relationship("ChatSession", back_populates="messages")


# Columns added since the first version.
NEW_COLUMNS = {
    "chat_messages": {
        "sources": "JSON", "steps": "JSON", "grounded": "VARCHAR", "followups": "JSON",
    },
    "documents": {"summary": "TEXT", "questions": "JSON"},
}


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    # create_all never alters existing tables, so add columns newer than the user's database.
    with engine.begin() as conn:
        for table, columns in NEW_COLUMNS.items():
            existing = {c["name"] for c in inspect(conn).get_columns(table)}
            for name, sql_type in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}"))


init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
