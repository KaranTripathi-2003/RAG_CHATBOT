import os
from typing import List
from langchain.schema import Document
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_chroma import Chroma
from config import CHROMA_DIR, EMBED_MODEL


_embeddings = None


def get_embeddings():
    """Load local embedding model once and cache it."""
    global _embeddings
    if _embeddings is None:
        _embeddings = HuggingFaceEmbeddings(model_name=EMBED_MODEL)
    return _embeddings


def get_vector_store():
    """Load or create ChromaDB vector store."""
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=get_embeddings(),
        collection_name="my_notes",
    )


def store_chunks(chunks: List[Document], doc_id: str):
    """Store chunks with doc_id (and user_id already in metadata)."""
    for chunk in chunks:
        chunk.metadata["doc_id"] = doc_id
    
    os.makedirs(CHROMA_DIR, exist_ok=True)
    store = get_vector_store()
    store.add_documents(chunks)
