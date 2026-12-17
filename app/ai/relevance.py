"""
HybridRelevanceScorer lives in app/ai, not app/memory, for the same reason
LLMExtractor does (see app/ai/extraction.py) — it depends on
EmbeddingProvider, and app/memory must stay free of any AI/ML dependency
so it stays usable by a future desktop client without one.

Implements the same RelevanceScorer protocol KeywordRelevanceScorer does
(app/memory/relevance.py) — MemoryService doesn't know or care which kind
it was given; both are just "something with a score() method."

final_score = semantic_weight   * semantic_similarity   (0 if no embedding provider configured)
            + keyword_weight    * keyword_overlap
            + importance_weight * importance
            + recency_weight    * recency_factor
            + access_weight     * access_frequency_factor

No embedding provider configured is a valid, honest state (see
app/ai/embeddings.py) — the semantic term simply contributes 0 and its
weight is redistributed to keyword, rather than faking semantic scoring
with a meaningless vector. This means Lumi's retrieval quality
degrades gracefully to "keyword + importance + recency + access" exactly
like Phase 2.5's original scorer, never crashes, and never pretends to be
smarter than it currently is.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

from app.ai.embeddings import EmbeddingProvider, EmbeddingProviderError, cosine_similarity
from app.memory.models import MemoryRecord
from app.memory.relevance import tokenize

# Weights sum to 1.0 when a semantic provider is configured. Deliberately
# module-level constants with constructor overrides, not environment
# variables — three or four tunable numbers don't need a second
# configuration surface, and tests exercise custom weights directly.
DEFAULT_SEMANTIC_WEIGHT = 0.35
DEFAULT_KEYWORD_WEIGHT = 0.25
DEFAULT_IMPORTANCE_WEIGHT = 0.20
DEFAULT_RECENCY_WEIGHT = 0.10
DEFAULT_ACCESS_WEIGHT = 0.10

# When there's no embedding provider, semantic's weight folds into
# keyword — the single most reliable signal without semantics — rather
# than being silently dropped and shrinking every score.
_NO_SEMANTIC_KEYWORD_WEIGHT = DEFAULT_KEYWORD_WEIGHT + DEFAULT_SEMANTIC_WEIGHT


class HybridRelevanceScorer:
    def __init__(
        self,
        embedding_provider: Optional[EmbeddingProvider] = None,
        semantic_weight: float = DEFAULT_SEMANTIC_WEIGHT,
        keyword_weight: float = DEFAULT_KEYWORD_WEIGHT,
        importance_weight: float = DEFAULT_IMPORTANCE_WEIGHT,
        recency_weight: float = DEFAULT_RECENCY_WEIGHT,
        access_weight: float = DEFAULT_ACCESS_WEIGHT,
    ):
        self.embedding_provider = embedding_provider
        self.semantic_weight = semantic_weight if embedding_provider else 0.0
        self.keyword_weight = keyword_weight if embedding_provider else (keyword_weight + semantic_weight)
        self.importance_weight = importance_weight
        self.recency_weight = recency_weight
        self.access_weight = access_weight

        # Query embeddings are cached per scorer instance — a single
        # ranking pass calls score() once per memory with the SAME query,
        # so without this every memory would re-embed the identical query
        # text. The scorer is short-lived (built fresh per request via
        # MemoryService(scorer=...)), so this cache never grows unbounded.
        self._query_embedding_cache: Dict[str, Optional[list]] = {}

    def score(self, memory: MemoryRecord, query: str, now: datetime) -> float:
        query_tokens = tokenize(query)
        memory_tokens = tokenize(memory.content)
        keyword_overlap = (
            len(query_tokens & memory_tokens) / len(query_tokens | memory_tokens)
            if query_tokens and memory_tokens
            else 0.0
        )

        semantic_score = self._semantic_score(memory, query)

        reference = memory.last_accessed_at or memory.updated_at
        age_days = max(0.0, (now - reference).total_seconds() / 86400)
        recency_factor = 0.5 ** (age_days / 30)

        access_factor = min(1.0, memory.access_count / 10)

        # A superseded memory (see app/memory/lifecycle.py's supersession
        # helpers) is still fully visible and deletable, but should rank
        # below its replacement — a light penalty, not exclusion.
        supersession_penalty = 0.5 if memory.metadata.get("superseded_by_id") else 1.0

        score = (
            self.semantic_weight * semantic_score
            + self.keyword_weight * keyword_overlap
            + self.importance_weight * memory.importance
            + self.recency_weight * recency_factor
            + self.access_weight * access_factor
        )
        return score * supersession_penalty

    def _semantic_score(self, memory: MemoryRecord, query: str) -> float:
        if self.embedding_provider is None or not memory.embedding:
            return 0.0

        if query not in self._query_embedding_cache:
            try:
                self._query_embedding_cache[query] = self.embedding_provider.embed(query)
            except EmbeddingProviderError:
                self._query_embedding_cache[query] = None

        query_embedding = self._query_embedding_cache[query]
        if query_embedding is None:
            return 0.0

        return max(0.0, cosine_similarity(query_embedding, memory.embedding))
