from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _env_str(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_bool(name: str, default: bool) -> bool:
    default_str = "true" if default else "false"
    return os.environ.get(name, default_str).lower() == "true"


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, str(default)))


@dataclass(frozen=True)
class Config:
    # Every field below uses default_factory, not a bare
    # `= os.environ.get(...)` expression — a bare default is evaluated
    # exactly ONCE, at class-definition time (module import), so a test
    # (or any caller) changing the environment afterward has no effect on
    # subsequently-constructed instances. This is the same bug class
    # already fixed twice before in this project (app/memory/lifecycle.py
    # in Phase 2.5, desktop/config.py in Phase 8) — fixed here proactively
    # while adding Phase 10's provider-specific keys, which need reliable
    # per-test env configuration to test at all.
    database_url: str = field(default_factory=lambda: _env_str("DATABASE_URL", "sqlite:///lumi.db"))
    debug: bool = field(default_factory=lambda: _env_bool("DEBUG", True))
    env: str = field(default_factory=lambda: _env_str("LUMI_ENV", "development"))
    tick_seconds: int = field(default_factory=lambda: _env_int("LUMI_TICK_SECONDS", 300))

    # AI layer (Phase 3, extended Phase 10 for multi-provider support).
    # ai_enabled is a manual override — set it to false to force
    # deterministic-only behavior even with a key present (useful for
    # cost control or offline dev).
    ai_enabled: bool = field(default_factory=lambda: _env_bool("AI_ENABLED", True))
    ai_provider: str = field(default_factory=lambda: _env_str("AI_PROVIDER", "anthropic"))
    ai_model: str = field(default_factory=lambda: _env_str("AI_MODEL", ""))
    ai_api_key: str = field(default_factory=lambda: _env_str("AI_API_KEY", ""))  # Anthropic-specific, despite the generic name (kept for backward compatibility — see README's Phase 10 section)
    ai_temperature: float = field(default_factory=lambda: _env_float("AI_TEMPERATURE", 0.8))
    ai_max_tokens: int = field(default_factory=lambda: _env_int("AI_MAX_TOKENS", 400))

    # Gemini-specific configuration (Phase 10) — deliberately separate
    # from ai_api_key/ai_model, not reusing the generic AI_* names, so
    # selecting AI_PROVIDER=gemini never requires AI_API_KEY to be set,
    # and switching AI_PROVIDER back to "anthropic" doesn't require
    # touching or clearing GEMINI_API_KEY either. Both can be configured
    # at once; only the selected AI_PROVIDER's key is ever used.
    gemini_api_key: str = field(default_factory=lambda: _env_str("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: _env_str("GEMINI_MODEL", ""))

    # Context budgeting (requirement 13) — counts, not token counting, for v1.
    ai_max_recent_messages: int = field(default_factory=lambda: _env_int("AI_MAX_RECENT_MESSAGES", 6))
    ai_max_relevant_memories: int = field(default_factory=lambda: _env_int("AI_MAX_RELEVANT_MEMORIES", 4))

    # Semantic memory (Phase 7). Leave EMBEDDING_API_KEY blank to run
    # retrieval on keyword + importance + recency + access frequency only
    # (KeywordRelevanceScorer) — a fully functional, honest state, not a
    # degraded error. Independent of AI_PROVIDER — selecting Gemini for
    # conversation does NOT imply Gemini (or anything else) for
    # embeddings; Voyage remains a separate, independently-configured
    # system. See README's Phase 7 and Phase 10 sections.
    embedding_enabled: bool = field(default_factory=lambda: _env_bool("EMBEDDING_ENABLED", True))
    embedding_provider: str = field(default_factory=lambda: _env_str("EMBEDDING_PROVIDER", "voyage"))
    embedding_model: str = field(default_factory=lambda: _env_str("EMBEDDING_MODEL", ""))
    embedding_api_key: str = field(default_factory=lambda: _env_str("EMBEDDING_API_KEY", ""))


def get_config() -> Config:
    return Config()
