"""Measure how often search finds the passage that answers a question.

    python backend/evals/retrieval.py

Indexes a few long Wikipedia articles together, asks questions worded differently from the text, and
checks whether the passages found contain the known answer. Needs no API key. The articles are
downloaded once into data/eval, apart from your own documents.
"""
import os
import re
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
os.environ["DATA_DIR"] = os.getenv("EVAL_DIR") or str(BACKEND.parent / "data" / "eval")
sys.path.insert(0, str(BACKEND))

from rag.chunker import split_documents
from rag.loader import load_from_url
from rag.retriever import hybrid_search
from rag.store import get_chunks, store_chunks

USER = "eval"

# Article: [(question, pattern that the answering passage must match)]
QUESTIONS = {
    "Photosynthesis": [
        ("Which pigment makes leaves look green?", r"chlorophyll.{0,200}green|green.{0,200}chlorophyll"),
        ("Who worked out the chemical equation of photosynthesis by studying purple sulfur bacteria?", r"van Niel"),
        ("What enzyme captures carbon dioxide from the air in plants?", r"RuBisCO.{0,200}(captures|fix|CO)"),
        ("Who showed that a plant could restore air that a candle had damaged?", r"Priestley"),
        ("How do desert plants such as cacti avoid losing water while taking in CO2?", r"\bCAM\b.{0,300}night|night.{0,300}\bCAM\b"),
    ],
    "Mitochondrion": [
        ("Why do scientists think mitochondria were once free-living bacteria?", r"endosymbio"),
        ("How many genes does human mitochondrial DNA have?", r"37 genes"),
        ("What are the folds of the inner membrane called?", r"cristae"),
        ("Which parent do you usually get your mitochondria from?", r"matern|mother"),
        ("Who came up with the phrase powerhouse of the cell?", r"Siekevitz"),
    ],
    "Thirty_Years%27_War": [
        ("How many people died in the conflict?", r"(4\.5|8) (to|and|million)|8 million"),
        ("What happened when officials were thrown out of a window in Prague?", r"[Dd]efenestration"),
        ("Which Swedish king was killed in battle in 1632?", r"Gustavus.{0,300}(killed|death|died)|L.tzen"),
        ("Which treaties ended the fighting in 1648?", r"Westphalia"),
        ("Which general commanding the Imperial army was assassinated?", r"Wallenstein.{0,400}(assassinat|killed|murder)|(assassinat|killed|murder).{0,400}Wallenstein"),
    ],
    "Black_hole": [
        ("What is the boundary called past which nothing can get out?", r"event horizon"),
        ("Who predicted that black holes give off thermal radiation?", r"Hawking"),
        ("What was the first black hole ever photographed?", r"(M87|Messier 87)"),
        ("How big is the black hole at the centre of our galaxy?", r"4\.3 million|Sagittarius A"),
        ("When were gravitational waves from a merger first detected?", r"(14 September 2015|2015.{0,200}LIGO|LIGO.{0,200}2015)"),
    ],
    "Great_Depression": [
        ("How much did world output fall between 1929 and 1932?", r"15%"),
        ("What share of American workers had no job at the worst point?", r"(23|24\.9|25|24)\s?%"),
        ("Which tariff law made international trade collapse further?", r"Smoot"),
        ("What was the nickname for the day in October 1929 when shares crashed?", r"Black (Tuesday|Thursday|Monday)"),
        ("What did Roosevelt call his recovery programme?", r"New Deal"),
    ],
    "DNA": [
        ("Who took the X-ray photo that helped reveal the double helix?", r"Franklin|Gosling"),
        ("Which base pairs with adenine?", r"adenine.{0,120}thymine|thymine.{0,120}adenine|A.T"),
        ("Who first isolated DNA?", r"Miescher"),
        ("What enzyme copies DNA strands?", r"DNA polymerase"),
        ("How is DNA used to identify criminals?", r"(forensic|DNA profiling|fingerprint)"),
    ],
}


def build_index() -> None:
    have = {d.metadata["doc_id"] for d in get_chunks(USER)}
    for article in QUESTIONS:
        if article not in have:
            pages = load_from_url(f"https://en.wikipedia.org/wiki/{article}")
            store_chunks(split_documents(pages), article, USER)


def first_hit(docs, pattern: str) -> int | None:
    for rank, doc in enumerate(docs, start=1):
        if re.search(pattern, doc.page_content, re.DOTALL):
            return rank
    return None


def evaluate(search, label: str) -> None:
    ranks, misses = [], []
    start = time.perf_counter()
    for article, questions in QUESTIONS.items():
        for question, pattern in questions:
            # Only the right article counts: a pattern may match by chance elsewhere.
            docs = search([question], USER)
            ranks.append(rank := first_hit(
                [d if d.metadata["doc_id"] == article else d.model_copy(update={"page_content": ""})
                 for d in docs], pattern))
            if rank is None:
                misses.append(question)
    seconds = (time.perf_counter() - start) / len(ranks)
    found = [r for r in ranks if r]
    print(f"{label}: first {sum(r == 1 for r in found)}/{len(ranks)}, "
          f"top 3 {sum(r <= 3 for r in found)}/{len(ranks)}, found {len(found)}/{len(ranks)}, "
          f"MRR {sum(1 / r for r in found) / len(ranks):.2f}, {seconds:.2f}s per question")
    for question in misses:
        print("  missed:", question)


def check_answers_exist() -> None:
    chunks = get_chunks(USER)
    for article, questions in QUESTIONS.items():
        text = [d for d in chunks if d.metadata["doc_id"] == article]
        for question, pattern in questions:
            if first_hit(text, pattern) is None:
                print("  no passage has the answer, fix this question:", question)


if __name__ == "__main__":
    build_index()
    print(len(get_chunks(USER)), "passages indexed")
    check_answers_exist()
    evaluate(hybrid_search, "search")
