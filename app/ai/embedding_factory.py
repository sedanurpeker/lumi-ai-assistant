"""
Builds an EmbeddingProvider from config, or None. Mirrors
app/ai/factory.py's build_ai_providers — same "unconfigured is a valid
state" philosophy, just without a deterministic fallback: there's no
honest deterministic substitute for semantic embeddings the way
DeterministicFallbackProvider is an honest substitute for chat (a fake
embedding would silently corrupt ranking rather than obviously degrade
it), so "not configured" simply means HybridRelevanceScorer runs with
semantic_weight=0 rather than swapping in a fake.
"""

from __future__ import annotations

import logging
from typing import Optional

from app.ai.embeddings import EmbeddingProvider, EmbeddingProviderError
from app.ai.providers.voyage_embedding_provider import VoyageEmbeddingProvider, DEFAULT_MODEL

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = {"voyage"}


def build_embedding_provider(config) -> Optional[EmbeddingProvider]:
    if not config.embedding_enabled or not config.embedding_api_key.strip():
        return None

    provider_name = (config.embedding_provider or "").strip().lower()

    if provider_name == "voyage":
        try:
            return VoyageEmbeddingProvider(
                api_key=config.embedding_api_key,
                model=config.embedding_model or DEFAULT_MODEL,
            )
        except EmbeddingProviderError:
            logger.warning("Failed to initialize Voyage embedding provider; semantic retrieval disabled.")
            return None

    if provider_name:
        logger.warning(
            "EMBEDDING_PROVIDER='%s' is not supported (supported: %s); semantic retrieval disabled.",
            provider_name,
            sorted(SUPPORTED_PROVIDERS),
        )

    return None
