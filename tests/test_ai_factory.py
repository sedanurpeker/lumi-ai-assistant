"""
Tests for app/ai/factory.py's provider selection — specifically the
Phase 10 requirement that selecting one provider never requires the
other provider's API key.
"""

from app.ai.factory import build_ai_providers, SUPPORTED_PROVIDERS
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.gemini_provider import GeminiProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.config import Config


def make_config(**overrides):
    base = dict(
        database_url="sqlite:///:memory:", debug=True, env="test", tick_seconds=300,
        ai_enabled=True, ai_provider="anthropic", ai_model="", ai_api_key="",
        ai_temperature=0.8, ai_max_tokens=400, gemini_api_key="", gemini_model="",
        ai_max_recent_messages=6, ai_max_relevant_memories=4,
        embedding_enabled=True, embedding_provider="voyage", embedding_model="", embedding_api_key="",
    )
    base.update(overrides)
    return Config(**base)


def test_anthropic_selected_with_only_anthropic_key():
    config = make_config(ai_provider="anthropic", ai_api_key="sk-ant-fake-key")
    primary, fallback = build_ai_providers(config)
    assert isinstance(primary, AnthropicProvider)
    assert isinstance(fallback, DeterministicFallbackProvider)


def test_gemini_selected_with_only_gemini_key():
    """The core Phase 10 requirement: AI_PROVIDER=gemini must work with
    GEMINI_API_KEY alone — AI_API_KEY (Anthropic's) must never be
    required or even read."""
    config = make_config(ai_provider="gemini", ai_api_key="", gemini_api_key="fake-gemini-key")
    primary, fallback = build_ai_providers(config)
    assert isinstance(primary, GeminiProvider)
    assert isinstance(fallback, DeterministicFallbackProvider)


def test_gemini_selected_but_no_gemini_key_falls_back():
    config = make_config(ai_provider="gemini", ai_api_key="sk-ant-fake", gemini_api_key="")
    primary, fallback = build_ai_providers(config)
    # Anthropic's key being present must NOT cause Gemini to somehow use it.
    assert primary is fallback
    assert isinstance(primary, DeterministicFallbackProvider)


def test_anthropic_selected_but_no_anthropic_key_falls_back():
    config = make_config(ai_provider="anthropic", ai_api_key="", gemini_api_key="fake-gemini-key")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback


def test_both_keys_present_only_selected_provider_used():
    config = make_config(ai_provider="gemini", ai_api_key="sk-ant-fake", gemini_api_key="fake-gemini-key")
    primary, fallback = build_ai_providers(config)
    assert isinstance(primary, GeminiProvider)

    config2 = make_config(ai_provider="anthropic", ai_api_key="sk-ant-fake", gemini_api_key="fake-gemini-key")
    primary2, fallback2 = build_ai_providers(config2)
    assert isinstance(primary2, AnthropicProvider)


def test_switching_provider_back_to_anthropic_does_not_need_gemini_key_cleared():
    config = make_config(ai_provider="anthropic", ai_api_key="sk-ant-fake", gemini_api_key="stale-leftover-key")
    primary, fallback = build_ai_providers(config)
    assert isinstance(primary, AnthropicProvider)


def test_ai_disabled_ignores_any_provider_or_key():
    config = make_config(ai_enabled=False, ai_provider="gemini", gemini_api_key="fake-key")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback


def test_unsupported_provider_name_falls_back():
    config = make_config(ai_provider="openai", ai_api_key="whatever")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback


def test_no_provider_configured_falls_back():
    config = make_config(ai_provider="", ai_api_key="", gemini_api_key="")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback


def test_supported_providers_includes_both():
    assert "anthropic" in SUPPORTED_PROVIDERS
    assert "gemini" in SUPPORTED_PROVIDERS


def test_zero_config_startup_still_works():
    """The default Config() with nothing set must never crash and must
    produce a fully functional fallback-only setup."""
    config = make_config()  # ai_provider="anthropic" but no keys at all
    primary, fallback = build_ai_providers(config)
    assert primary is fallback
    assert isinstance(primary, DeterministicFallbackProvider)
