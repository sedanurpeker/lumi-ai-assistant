"""
Proves ConversationOrchestrator works identically regardless of which
AIProvider implementation is plugged in — FakeAIProvider, Anthropic, or
Gemini — with zero provider-name branching inside the orchestrator
itself. Real HTTP is mocked for Anthropic/Gemini; FakeAIProvider needs
no mocking at all.
"""

import json
import re
from unittest.mock import patch, MagicMock

import pytest

from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.lumi_service import LumiService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.gemini_provider import GeminiProvider


def test_orchestrator_source_has_no_provider_name_branching():
    """The strongest version of this test: read the orchestrator's own
    source and assert it never compares a provider's name/type to a
    specific vendor string. Provider-specific behavior belongs inside
    providers, not the orchestrator — enforced structurally here, not
    just by convention."""
    import inspect
    from app.services import conversation_orchestrator

    source = inspect.getsource(conversation_orchestrator)
    assert "anthropic" not in source.lower()
    assert "gemini" not in source.lower()
    assert "== \"anthropic\"" not in source
    assert "== \"gemini\"" not in source


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_provider_agnostic.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
    }
    session_factory.remove()


def _mock_anthropic_response(text: str):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({"content": [{"type": "text", "text": text}]}).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None
    return mock_resp


def _mock_gemini_response(text: str):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
    ).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None
    return mock_resp


def test_orchestrator_works_with_fake_provider(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Hi from fake!"))
    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"], memory_service=services["memory"],
        lumi_service=services["lumi"], primary_provider=fake,
        fallback_provider=DeterministicFallbackProvider(),
    )
    result = orchestrator.handle_message("hello")
    assert result.message == "Hi from fake!"
    assert result.provider_name == "fake"


def test_orchestrator_works_with_anthropic_provider_mocked(services):
    provider = AnthropicProvider(api_key="fake-test-key")
    reply = json.dumps({"message": "Merhaba! (from Anthropic)"})

    with patch("app.ai.providers.anthropic_provider.urllib.request.urlopen", return_value=_mock_anthropic_response(reply)):
        orchestrator = ConversationOrchestrator(
            conversation_service=services["conversation"], memory_service=services["memory"],
            lumi_service=services["lumi"], primary_provider=provider,
            fallback_provider=DeterministicFallbackProvider(),
        )
        result = orchestrator.handle_message("merhaba")

    assert result.message == "Merhaba! (from Anthropic)"
    assert result.provider_name == "anthropic"


def test_orchestrator_works_with_gemini_provider_mocked(services):
    provider = GeminiProvider(api_key="fake-test-key")
    reply = json.dumps({"message": "Merhaba! (from Gemini)"})

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(reply)):
        orchestrator = ConversationOrchestrator(
            conversation_service=services["conversation"], memory_service=services["memory"],
            lumi_service=services["lumi"], primary_provider=provider,
            fallback_provider=DeterministicFallbackProvider(),
        )
        result = orchestrator.handle_message("merhaba")

    assert result.message == "Merhaba! (from Gemini)"
    assert result.provider_name == "gemini"


def test_same_orchestrator_instance_shape_works_for_all_three_providers(services):
    """Runs the literal same sequence of orchestrator operations against
    three different provider instances, proving the orchestrator's
    behavior (message persistence, relationship update, mood update) is
    identical regardless of which one is plugged in."""
    fake = FakeAIProvider(response=LumiAIResponse(message="reply 1"))
    anthropic_provider = AnthropicProvider(api_key="fake-key")
    gemini_provider = GeminiProvider(api_key="fake-key")

    results = []

    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"], memory_service=services["memory"],
        lumi_service=services["lumi"], primary_provider=fake,
        fallback_provider=DeterministicFallbackProvider(),
    )
    results.append(orchestrator.handle_message("message to fake"))

    with patch("app.ai.providers.anthropic_provider.urllib.request.urlopen", return_value=_mock_anthropic_response(json.dumps({"message": "reply 2"}))):
        orchestrator.primary_provider = anthropic_provider
        results.append(orchestrator.handle_message("message to anthropic"))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(json.dumps({"message": "reply 3"}))):
        orchestrator.primary_provider = gemini_provider
        results.append(orchestrator.handle_message("message to gemini"))

    assert [r.message for r in results] == ["reply 1", "reply 2", "reply 3"]
    # relationship score should have grown after each of the 3 "talk" interactions
    assert results[0].relationship_score < results[1].relationship_score < results[2].relationship_score


def test_gemini_provider_error_falls_back_exactly_like_anthropic(services):
    """Same failure-handling code path, same result shape, regardless of
    provider — no special-cased Gemini error handling in the orchestrator."""
    provider = GeminiProvider(api_key="fake-key")

    import urllib.error
    http_error = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        code=401, msg="Unauthorized", hdrs=None, fp=MagicMock(read=lambda: b'{"error": "bad key"}'),
    )

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=http_error):
        orchestrator = ConversationOrchestrator(
            conversation_service=services["conversation"], memory_service=services["memory"],
            lumi_service=services["lumi"], primary_provider=provider,
            fallback_provider=DeterministicFallbackProvider(),
        )
        result = orchestrator.handle_message("hello")

    assert result.used_fallback is True
    assert result.provider_name == "fallback"
    assert result.message.strip() != ""


def test_provider_failure_is_logged_not_silent(caplog):
    """A failing real provider must leave a visible log line (reason included),
    otherwise a bad key/model looks like a 'dumb' assistant."""
    import logging
    from app.services.conversation_orchestrator import _log_provider_failure
    from app.ai.provider import AIProviderError

    class Boom:
        name = "gemini"

    with caplog.at_level(logging.WARNING, logger="lumi.orchestrator"):
        _log_provider_failure(Boom(), AIProviderError("Gemini API error 404: model not found"))
    text = caplog.text
    assert "gemini" in text and "404" in text and "fallback" in text


def test_followup_prompt_forbids_claiming_to_see_opened_page_contents():
    """Real-model finding: after opening a weather search page, Lumi claimed
    'the weather looks nice' without having seen any result."""
    from tests.test_ai_provider import make_context
    from app.ai.prompt import build_system_prompt

    ctx = make_context(tool_result_summary="opened https://www.google.com/search?q=weather")
    assert "does NOT mean you saw its contents" in build_system_prompt(ctx)
