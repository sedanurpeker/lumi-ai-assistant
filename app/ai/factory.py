"""
Builds (primary, fallback) providers from config. Callers never need an
"is AI even on" branch: when AI isn't configured or enabled, primary IS
the fallback instance, so calling primary always works and the rest of
the pipeline (orchestrator, extraction) doesn't change behavior based on
configuration — it just naturally gets deterministic output either way.

Provider selection (Phase 10): each supported provider has its own,
independently-configured API key — selecting AI_PROVIDER=gemini never
requires AI_API_KEY (Anthropic's key) to be set, and vice versa. This is
why the "is a key present" check happens PER PROVIDER inside the
provider_name branch below, not once up front against a single generic
key the way Phase 3 originally did it.
"""

from __future__ import annotations

import logging

from app.ai.provider import AIProvider, AIProviderError
from app.ai.providers.anthropic_provider import AnthropicProvider, DEFAULT_MODEL as ANTHROPIC_DEFAULT_MODEL
from app.ai.providers.gemini_provider import GeminiProvider, DEFAULT_MODEL as GEMINI_DEFAULT_MODEL
from app.ai.providers.fallback_provider import DeterministicFallbackProvider

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = {"anthropic", "gemini"}


def build_ai_providers(config) -> "tuple[AIProvider, AIProvider]":
    fallback = DeterministicFallbackProvider()

    if not config.ai_enabled:
        return fallback, fallback

    provider_name = (config.ai_provider or "").strip().lower()

    if provider_name == "anthropic":
        if not config.ai_api_key.strip():
            return fallback, fallback
        try:
            primary = AnthropicProvider(
                api_key=config.ai_api_key,
                model=config.ai_model or ANTHROPIC_DEFAULT_MODEL,
                temperature=config.ai_temperature,
                max_tokens=config.ai_max_tokens,
            )
            return primary, fallback
        except AIProviderError:
            logger.warning("Failed to initialize Anthropic provider; using deterministic fallback only.")
            return fallback, fallback

    if provider_name == "gemini":
        if not config.gemini_api_key.strip():
            return fallback, fallback
        try:
            primary = GeminiProvider(
                api_key=config.gemini_api_key,
                model=config.gemini_model or GEMINI_DEFAULT_MODEL,
                temperature=config.ai_temperature,
                max_tokens=config.ai_max_tokens,
            )
            return primary, fallback
        except AIProviderError:
            logger.warning("Failed to initialize Gemini provider; using deterministic fallback only.")
            return fallback, fallback

    if provider_name:
        logger.warning(
            "AI_PROVIDER='%s' is not supported (supported: %s); using deterministic fallback only.",
            provider_name,
            sorted(SUPPORTED_PROVIDERS),
        )

    return fallback, fallback
