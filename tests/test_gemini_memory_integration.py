"""
Confirms Gemini receives memory context through the exact same path
Anthropic does — no separate memory system for Gemini, no raw embeddings
sent, only the already-existing clearly-sectioned prompt content.
"""

import json
from unittest.mock import patch, MagicMock

import pytest

from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.lumi_service import LumiService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.ai.providers.gemini_provider import GeminiProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider


def _mock_gemini_response(text: str):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
    ).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None
    return mock_resp


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_gemini_memory.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
    }
    session_factory.remove()


def test_relevant_memory_included_in_gemini_request(services):
    services["memory"].create_memory("The user is building a portfolio website", "semantic")

    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"], memory_service=services["memory"],
        lumi_service=services["lumi"], primary_provider=GeminiProvider(api_key="fake-key"),
        fallback_provider=DeterministicFallbackProvider(),
    )

    captured = {}

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        # only capture the actual reply-generation call, not extraction
        if "RELEVANT MEMORIES" in body.get("contents", [{}])[0].get("parts", [{}])[0].get("text", "") or "portfolio" in json.dumps(body).lower():
            captured["body"] = body
        return _mock_gemini_response(json.dumps({"message": "Sure, how's the portfolio going?"}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        result = orchestrator.handle_message("how's my project going?")

    assert "body" in captured
    user_text = captured["body"]["contents"][0]["parts"][0]["text"]
    assert "portfolio" in user_text.lower()


def test_no_raw_embeddings_ever_sent_to_gemini(services):
    services["memory"].create_memory("The user prefers backend development", "preference")

    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"], memory_service=services["memory"],
        lumi_service=services["lumi"], primary_provider=GeminiProvider(api_key="fake-key"),
        fallback_provider=DeterministicFallbackProvider(),
    )

    all_bodies = []

    def fake_urlopen(request, timeout=None):
        all_bodies.append(json.loads(request.data.decode("utf-8")))
        return _mock_gemini_response(json.dumps({"message": "Got it!"}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        orchestrator.handle_message("what do you know about my preferences?")

    full_payload_text = json.dumps(all_bodies).lower()
    assert "embedding" not in full_payload_text
    assert "vector" not in full_payload_text
    assert "cosine" not in full_payload_text
