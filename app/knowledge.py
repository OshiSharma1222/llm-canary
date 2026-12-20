"""The knowledge base and a deliberately simple retriever.

This is the "R" in RAG (retrieval-augmented generation): before asking the LLM,
find the help-center articles that match the question and give them to the model.

We use keyword overlap instead of embeddings + a vector database so you can read
and debug every line. Swapping this for embeddings (pgvector, Qdrant) is a good
upgrade exercise once the canary pipeline works.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .config import ROOT

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
    "how", "i", "if", "in", "is", "it", "my", "of", "on", "or", "our", "the", "to", "we",
    "what", "when", "where", "which", "who", "why", "with", "you", "your", "me", "get",
    "there", "this", "that", "will", "would", "should", "could", "any", "all", "about",
}


def _stem(word: str) -> str:
    """A crude stemmer so 'invoices' matches 'invoice' and 'failed' matches 'fail'."""
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 5 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(w) for w in words if w not in STOPWORDS and len(w) > 1]


@dataclass(frozen=True)
class Doc:
    id: str
    topic: str
    title: str
    text: str


class KnowledgeBase:
    def __init__(self, docs: list[Doc]):
        self.docs = docs
        self._index = {d.id: set(tokenize(f"{d.title} {d.text}")) for d in docs}

    @classmethod
    def load(cls, path: str | Path = ROOT / "data" / "knowledge_base.json") -> "KnowledgeBase":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([Doc(**item) for item in raw])

    def search(self, query: str, k: int = 2) -> list[Doc]:
        """Return up to k docs, best match first. Docs with zero overlap are dropped."""
        q = set(tokenize(query))
        scored = [(len(q & self._index[d.id]), d) for d in self.docs]
        scored.sort(key=lambda pair: pair[0], reverse=True)  # stable: ties keep file order
        return [doc for score, doc in scored[:k] if score > 0]
