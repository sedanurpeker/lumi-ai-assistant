"""
EmbeddingProvider: the interface any embedding backend implements, mirroring
how AIProvider works for chat. Kept in app/ai (not app/memory) for the same
reason LLMExtractor lives in app/ai/extraction.py rather than
app/memory/extraction.py — app/memory stays free of any AI/ML dependency,
so it stays usable by a future desktop client (or anything else) that
doesn't want one dragged in.

No provider configured is a valid, honest state — not an error. Semantic
scoring simply doesn't contribute when there's no EmbeddingProvider, rather
than faking it with a meaningless vector. See app/memory/hybrid_relevance.py.
"""

from __future__ import annotations

import math
from typing import List, Protocol


class EmbeddingProviderError(Exception):
    """Raised when a provider can't produce an embedding — network failure,
    bad status code, missing credentials. Callers should treat this the
    same way AIProviderError is treated: degrade gracefully, never crash
    the conversation over a missing semantic signal."""


class EmbeddingProvider(Protocol):
    name: str
    dimensions: int

    def embed(self, text: str) -> List[float]:
        ...


def cosine_similarity(a: List[float], b: List[float]) -> float:
    """Returns a value in [-1, 1] (in practice [0, 1] for embeddings from
    the same model, which tend to occupy a narrow cone). Returns 0.0 for
    empty or mismatched-length vectors rather than raising — a missing or
    malformed embedding should just contribute nothing to a score, not
    break retrieval."""
    if not a or not b or len(a) != len(b):
        return 0.0

    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))

    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0

    return dot / (norm_a * norm_b)
