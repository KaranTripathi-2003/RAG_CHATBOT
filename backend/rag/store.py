"""Chroma vector store. Every read and write is scoped to one user."""
import re
import threading
from functools import lru_cache

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings

from config import CHROMA_DIR, EMBED_MODEL

ADD_BATCH = 1000  # Chroma rejects very large single inserts

_lock = threading.Lock()


@lru_cache(maxsize=1)
def get_embeddings():
    return HuggingFaceEmbeddings(model_name=EMBED_MODEL)


@lru_cache(maxsize=1)
def _open_store() -> Chroma:
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=get_embeddings(),
        collection_name="my_notes",
    )


def get_vector_store() -> Chroma:
    with _lock:  # lru_cache alone would let two first requests each load the model
        return _open_store()


def source_name(doc: Document) -> str:
    """The name to show for a chunk. Version 1 stored "<upload id>_<name>" under "filename"."""
    if old_name := doc.metadata.get("filename"):
        return re.sub(r"^[0-9a-f]{32}_", "", old_name)
    return doc.metadata.get("source", "document")


def user_filter(user_id: str, doc_ids: list[str] | None = None) -> dict:
    if not doc_ids:
        return {"user_id": user_id}
    return {"$and": [{"user_id": user_id}, {"doc_id": {"$in": list(doc_ids)}}]}


def store_chunks(chunks: list[Document], doc_id: str, user_id: str) -> None:
    for chunk in chunks:
        chunk.metadata.update(doc_id=doc_id, user_id=user_id)
    store = get_vector_store()
    try:
        for start in range(0, len(chunks), ADD_BATCH):
            store.add_documents(chunks[start:start + ADD_BATCH])
    except Exception:
        delete_chunks(doc_id, user_id)  # do not leave half a document searchable
        raise


def get_chunks(user_id: str, doc_ids: list[str] | None = None) -> list[Document]:
    """All of a user's chunks, in reading order."""
    data = get_vector_store().get(
        where=user_filter(user_id, doc_ids), include=["documents", "metadatas"]
    )
    docs = [
        Document(id=i, page_content=c, metadata=m)
        for i, c, m in zip(data["ids"], data["documents"], data["metadatas"])
    ]
    docs.sort(key=lambda d: (d.metadata.get("doc_id", ""), d.metadata.get("chunk_index", 0)))
    return docs


def sample(chunks: list[Document], limit: int) -> list[Document]:
    """At most `limit` chunks, spread evenly from start to end."""
    if len(chunks) <= limit:
        return chunks
    return [chunks[i * len(chunks) // limit] for i in range(limit)]


def delete_chunks(doc_id: str, user_id: str) -> None:
    get_vector_store().delete(where=user_filter(user_id, [doc_id]))
