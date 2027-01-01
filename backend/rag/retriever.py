"""Hybrid search: vectors find meaning, BM25 finds exact words, and RRF merges the two."""
import re

from langchain_core.documents import Document
from rank_bm25 import BM25Plus

from config import RETRIEVAL_K
from rag.store import get_chunks, get_vector_store, user_filter

RRF_K = 60  # standard reciprocal rank fusion constant


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def fuse(rankings: list[list[Document]]) -> list[Document]:
    """Merge ranked lists. A chunk ranked well by several lists comes out on top."""
    scores: dict[str, float] = {}
    docs: dict[str, Document] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking):
            scores[doc.id] = scores.get(doc.id, 0.0) + 1 / (RRF_K + rank + 1)
            docs[doc.id] = doc
    return [docs[i] for i in sorted(scores, key=scores.get, reverse=True)]


def hybrid_search(
    queries: list[str], user_id: str, doc_ids: list[str] | None = None, k: int = RETRIEVAL_K
) -> list[Document]:
    """Search for every query and return up to k chunks per query, best first."""
    corpus = get_chunks(user_id, doc_ids)
    if not corpus:
        return []
    corpus_tokens = [_tokens(d.page_content) for d in corpus]
    bm25 = BM25Plus(corpus_tokens) if any(corpus_tokens) else None
    store = get_vector_store()

    rankings = []
    for query in queries:
        rankings.append(
            store.similarity_search(query, k=k * 2, filter=user_filter(user_id, doc_ids))
        )
        words = set(_tokens(query))
        if bm25 and words:
            scores = bm25.get_scores(list(words))
            # BM25Plus gives every chunk a baseline score, so require a real word match.
            matches = [i for i, toks in enumerate(corpus_tokens) if words.intersection(toks)]
            matches.sort(key=lambda i: scores[i], reverse=True)
            rankings.append([corpus[i] for i in matches[:k * 2]])
    return fuse(rankings)[:k * len(queries)]
