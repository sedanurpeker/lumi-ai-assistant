"""
FakeEmbeddingProvider: test double only, never constructed outside tests/
(same rule as FakeAIProvider). Two modes:

1. Explicit vectors — pass a dict mapping exact text to a vector, for
   precise control over similarity in a test.
2. Topic-bucket mode (default) — texts are embedded based on a small set
   of hand-assigned "topic" keywords, so texts sharing a topic get high
   cosine similarity and texts from different topics get low similarity,
   regardless of shared words. This is what makes it possible to test
   "related meaning retrieves even without shared keywords" and
   "Turkish memory surfaces for an English query" deterministically,
   without a real model — it proves the retrieval PIPELINE (scoring,
   ranking, weighting) is correct. It does NOT prove real-world semantic
   quality; that requires a real model and a live key, which this
   project does not have in this environment (see README).
"""

from __future__ import annotations

from typing import Dict, List, Optional

DIMENSIONS = 8

# Topic buckets: any text containing one of these marker words gets a
# vector that's a one-hot-ish encoding of that topic, so texts in the same
# bucket are identical/near-identical in vector space regardless of exact
# wording or language, and texts in different buckets are orthogonal.
_TOPIC_MARKERS = {
    "backend": ["backend", "arka uç", "arka plan geliştirme", "sunucu tarafı", "server-side"],
    "frontend": ["frontend", "front-end", "ön yüz", "arayüz geliştirme"],
    "english_learning": ["english", "ingilizce", "i̇ngilizce"],
    "pasta": ["pasta", "makarna", "food", "yemek"],
    "portfolio": ["portfolio", "portfolyo"],
    "interview": ["interview", "mülakat"],
}


def _topic_vector(text: str) -> List[float]:
    text_lower = text.lower()
    vector = [0.0] * DIMENSIONS
    matched = False
    for i, (topic, markers) in enumerate(_TOPIC_MARKERS.items()):
        if i >= DIMENSIONS:
            break
        if any(marker in text_lower for marker in markers):
            vector[i] = 1.0
            matched = True
    if not matched:
        # Give unmatched text a small, distinct, deterministic signal
        # (based on length) so it's never literally the zero vector, but
        # stays far from every real topic bucket.
        vector[-1] = 0.1 + (len(text) % 10) * 0.01
    return vector


class FakeEmbeddingProvider:
    name = "fake"
    dimensions = DIMENSIONS

    def __init__(self, vectors: Optional[Dict[str, List[float]]] = None, raise_error: bool = False):
        self._vectors = vectors or {}
        self._raise_error = raise_error
        self.embed_calls: List[str] = []

    def embed(self, text: str) -> List[float]:
        self.embed_calls.append(text)
        if self._raise_error:
            from app.ai.embeddings import EmbeddingProviderError

            raise EmbeddingProviderError("Simulated embedding provider failure")
        if text in self._vectors:
            return self._vectors[text]
        return _topic_vector(text)
