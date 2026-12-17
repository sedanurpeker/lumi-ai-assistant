from dataclasses import replace
from datetime import datetime

import pytest

from app.ai.context import AIContext
from app.ai.extraction import CombinedExtractor, LLMExtractor
from app.ai.factory import build_ai_providers
from app.ai.provider import AIProviderError, LumiAIResponse
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.config import Config
from app.emotion.emotion_system import EmotionState
from app.memory.extraction import RuleBasedExtractor, ExtractedMemoryCandidate
from app.memory.models import MemoryType
from app.personality.personality import DEFAULT_PERSONALITY


def make_context(**overrides) -> AIContext:
    base = AIContext(
        user_message="hello",
        recent_messages=[],
        relevant_memories=[],
        emotion=EmotionState(),
        mood="happy",
        relationship_score=10,
        relationship_stage="companion",
        personality=DEFAULT_PERSONALITY,
        time="14:00",
        period="afternoon",
    )
    return replace(base, **overrides) if overrides else base


# ---------------------------------------------------------------- provider config / factory

def test_factory_returns_fallback_for_both_when_no_api_key():
    config = Config(ai_enabled=True, ai_provider="anthropic", ai_api_key="")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback
    assert isinstance(primary, DeterministicFallbackProvider)


def test_factory_returns_fallback_for_both_when_ai_disabled():
    config = Config(ai_enabled=False, ai_provider="anthropic", ai_api_key="sk-fake-key")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback


def test_factory_builds_anthropic_provider_when_configured():
    config = Config(ai_enabled=True, ai_provider="anthropic", ai_api_key="sk-fake-key", ai_model="claude-haiku-4-5-20251001")
    primary, fallback = build_ai_providers(config)
    assert isinstance(primary, AnthropicProvider)
    assert isinstance(fallback, DeterministicFallbackProvider)
    assert primary is not fallback


def test_factory_falls_back_for_unknown_provider_name():
    config = Config(ai_enabled=True, ai_provider="some_unsupported_provider", ai_api_key="sk-fake-key")
    primary, fallback = build_ai_providers(config)
    assert primary is fallback
    assert isinstance(primary, DeterministicFallbackProvider)


def test_anthropic_provider_requires_api_key():
    with pytest.raises(AIProviderError):
        AnthropicProvider(api_key="")


# ---------------------------------------------------------------- fake provider (test double correctness)

def test_fake_provider_returns_configured_response():
    response = LumiAIResponse(message="Custom reply")
    provider = FakeAIProvider(response=response)
    result = provider.generate_response(make_context())
    assert result.message == "Custom reply"


def test_fake_provider_default_response_reflects_context():
    provider = FakeAIProvider()
    result = provider.generate_response(make_context(mood="stressed"))
    assert "stressed" in result.message


def test_fake_provider_raises_when_configured_to():
    provider = FakeAIProvider(raise_on_generate=True)
    with pytest.raises(AIProviderError):
        provider.generate_response(make_context())


def test_fake_provider_tracks_calls():
    provider = FakeAIProvider()
    context = make_context()
    provider.generate_response(context)
    assert provider.generate_calls == [context]


# ---------------------------------------------------------------- deterministic fallback provider

def test_fallback_provider_always_produces_a_message():
    provider = DeterministicFallbackProvider()
    result = provider.generate_response(make_context())
    assert result.message.strip() != ""


def test_fallback_provider_reflects_relationship_stage():
    provider = DeterministicFallbackProvider()
    stranger = provider.generate_response(make_context(relationship_stage="stranger"))
    best_friend = provider.generate_response(make_context(relationship_stage="best_friend"))
    assert stranger.message != best_friend.message


def test_fallback_provider_extraction_delegates_to_rule_based():
    provider = DeterministicFallbackProvider()
    candidates = provider.extract_memories("Remember that I have a meeting on Friday.")
    assert len(candidates) == 1
    assert candidates[0].memory_type == MemoryType.SEMANTIC


def test_fallback_provider_never_raises():
    provider = DeterministicFallbackProvider()
    # even with an empty/unusual context it should always produce something
    result = provider.generate_response(make_context(relevant_memories=[], recent_messages=[]))
    assert result.message


# ---------------------------------------------------------------- bilingual fallback (Phase 5)

def test_fallback_provider_forced_turkish():
    provider = DeterministicFallbackProvider()
    result = provider.generate_response(make_context(language="tr", user_message="hello there"))
    assert any(ch in result.message for ch in ("Merhaba", "Selam", "Hey"))


def test_fallback_provider_forced_english():
    provider = DeterministicFallbackProvider()
    result = provider.generate_response(make_context(language="en", user_message="merhaba"))
    assert result.message.startswith(("Hi", "Hey"))


def test_fallback_provider_auto_detects_turkish_characters():
    provider = DeterministicFallbackProvider()
    result = provider.generate_response(make_context(language="auto", user_message="Naber, iyi misin?"))
    assert any(ch in result.message for ch in ("Merhaba", "Selam", "Hey"))


def test_fallback_provider_auto_defaults_to_english_for_ambiguous_input():
    provider = DeterministicFallbackProvider()
    result = provider.generate_response(make_context(language="auto", user_message="hello there, how are you"))
    assert result.message.startswith(("Hi", "Hey"))


# ---------------------------------------------------------------- LLM extraction / combining

def test_llm_extractor_delegates_to_provider():
    candidate = ExtractedMemoryCandidate(
        memory_type=MemoryType.GOAL, content="The user wants X", importance=0.6, confidence=0.8, source="llm_extracted"
    )
    provider = FakeAIProvider(memory_candidates=[candidate])
    extractor = LLMExtractor(provider)
    result = extractor.extract("some text")
    assert result == [candidate]


def test_combined_extractor_merges_rule_and_llm_candidates():
    llm_candidate = ExtractedMemoryCandidate(
        memory_type=MemoryType.GOAL, content="The user's goal: learn piano", importance=0.6, confidence=0.7, source="llm_extracted"
    )
    provider = FakeAIProvider(memory_candidates=[llm_candidate])
    combined = CombinedExtractor(RuleBasedExtractor(), LLMExtractor(provider))

    results = combined.extract("Remember that I have a dentist appointment.")
    types = {c.source for c in results}
    assert "rule_extracted" in types
    assert "llm_extracted" in types


def test_combined_extractor_drops_near_duplicate_llm_candidates():
    # This text will be caught by the rule-based extractor as a "remember" statement.
    text = "Remember that my sister's birthday is in July."
    rule_result = RuleBasedExtractor().extract(text)[0]

    # LLM "independently" notices almost the same fact.
    llm_candidate = ExtractedMemoryCandidate(
        memory_type=MemoryType.SEMANTIC, content=rule_result.content, importance=0.5, confidence=0.6, source="llm_extracted"
    )
    provider = FakeAIProvider(memory_candidates=[llm_candidate])
    combined = CombinedExtractor(RuleBasedExtractor(), LLMExtractor(provider))

    results = combined.extract(text)
    assert len(results) == 1  # the duplicate was not added twice


def test_combined_extractor_survives_llm_failure():
    provider = FakeAIProvider(raise_on_extract=True)
    combined = CombinedExtractor(RuleBasedExtractor(), LLMExtractor(provider))

    results = combined.extract("Remember that I have a dentist appointment.")
    assert len(results) == 1  # rule-based result still comes through
    assert results[0].source == "rule_extracted"


def test_combined_extractor_without_llm_extractor_is_rule_based_only():
    combined = CombinedExtractor(RuleBasedExtractor(), llm_extractor=None)
    results = combined.extract("What's the weather like?")
    assert results == []
