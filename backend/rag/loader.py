import os
from typing import List
from langchain.schema import Document
from langchain_community.document_loaders import (
    PyPDFLoader,
    TextLoader,
    CSVLoader,
    Docx2txtLoader,
    WebBaseLoader
)

SUPPORTED_FORMATS = {
    ".pdf": PyPDFLoader,
    ".txt": TextLoader,
    ".csv": CSVLoader,
    ".docx": Docx2txtLoader,
}


def load_document(file_path: str) -> List[Document]:
    """Load document based on file extension."""
    ext = os.path.splitext(file_path)[1].lower()
    
    if ext not in SUPPORTED_FORMATS:
        raise ValueError(f"Unsupported format '{ext}'. Supported: {list(SUPPORTED_FORMATS.keys())}")
    
    loader_class = SUPPORTED_FORMATS[ext]
    loader = loader_class(file_path)
    docs = loader.load()
    
    for doc in docs:
        doc.metadata["filename"] = os.path.basename(file_path)
    
    return docs


def load_from_url(url: str) -> List[Document]:
    """Load and parse content from a URL."""
    loader = WebBaseLoader(url)
    docs = loader.load()
    for doc in docs:
        doc.metadata["source_url"] = url
    return docs
