"""
Relevance scoring: given a query/context string, how relevant is a given
memory?

Deliberately deterministic and keyword-based for now (per Phase 2.5 scope —
no vector DB yet). The `RelevanceScorer` protocol is the seam: a future
embedding-based scorer implements the same `score()` signature and can be
swapped in via MemoryService(scorer=...) without touching retrieval logic
or callers.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import List, Protocol

from app.memory.models import MemoryRecord

_WORD_RE = re.compile(r"[a-zA-Z']+")

# Words too common to signal topical relevance on their own.
_STOPWORDS = {
    "a", "an", "the", "is", "am", "are", "was", "were", "be", "been",
    "i", "you", "me", "my", "your", "it", "to", "of", "in", "on", "for",
    "and", "or", "but", "with", "that", "this", "do", "does", "did",
    "have", "has", "had", "will", "would", "can", "could", "should",
    "about", "so", "just", "really", "very",
}


def tokenize(text: str) -> set:
    words = _WORD_RE.findall(text.lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


class RelevanceScorer(Protocol):
    def score(self, memory: MemoryRecord, query: str, now: datetime) -> float:
        ...


class KeywordRelevanceScorer:
    """
    score = 0.6 * keyword_overlap + 0.3 * importance + 0.1 * recency

    keyword_overlap is Jaccard similarity between query tokens and memory
    content tokens. A memory that shares no words with the query can still
    surface a little via importance/recency, but will rank low — this
    mirrors what a semantic scorer would eventually do, just without
    embeddings.
    """

    OVERLAP_WEIGHT = 0.6
    IMPORTANCE_WEIGHT = 0.3
    RECENCY_WEIGHT = 0.1

    def score(self, memory: MemoryRecord, query: str, now: datetime) -> float:
        query_tokens = tokenize(query)
        memory_tokens = tokenize(memory.content)

        if query_tokens and memory_tokens:
            overlap = len(query_tokens & memory_tokens) / len(query_tokens | memory_tokens)
        else:
            overlap = 0.0

        reference = memory.last_accessed_at or memory.updated_at
        age_days = max(0.0, (now - reference).total_seconds() / 86400)
        recency = 0.5 ** (age_days / 30)

        return (
            overlap * self.OVERLAP_WEIGHT
            + memory.importance * self.IMPORTANCE_WEIGHT
            + recency * self.RECENCY_WEIGHT
        )


def rank_by_relevance(
    memories: List[MemoryRecord],
    query: str,
    scorer: RelevanceScorer,
    now: datetime,
    top_k: int = 5,
    min_score: float = 0.0,
) -> List[MemoryRecord]:
    scored = [(scorer.score(m, query, now), m) for m in memories]
    scored = [(s, m) for s, m in scored if s >= min_score]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [m for _, m in scored[:top_k]]
