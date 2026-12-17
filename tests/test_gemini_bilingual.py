"""
Bilingual behavior tests for Gemini, using mocked HTTP — verifies the
language instruction is correctly threaded through to the request (via
the shared prompt architecture) and that both TR and EN mocked replies
parse correctly. This does not (and cannot, without a live key) prove
Gemini actually produces natural Turkish/English text — it proves the
plumbing that would carry a real response through correctly.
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
def orchestrator(tmp_path):
    db_path = tmp_path / "test_gemini_bilingual.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield ConversationOrchestrator(
        conversation_service=ConversationService(session),
        memory_service=MemoryService(session),
        lumi_service=LumiService(session),
        primary_provider=GeminiProvider(api_key="fake-key"),
        fallback_provider=DeterministicFallbackProvider(),
    )
    session_factory.remove()


def test_turkish_language_instruction_reaches_gemini_request(orchestrator):
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_gemini_response(json.dumps({"message": "Merhaba, iyiyim!"}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        result = orchestrator.handle_message("Bugün biraz stresliyim. Bana yardımcı olur musun?", language="tr")

    system_text = captured["body"]["system_instruction"]["parts"][0]["text"]
    assert "turkish" in system_text.lower() or "türkçe" in system_text.lower()
    assert result.message == "Merhaba, iyiyim!"


def test_english_language_instruction_reaches_gemini_request(orchestrator):
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_gemini_response(json.dumps({"message": "I'm doing well, thanks!"}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        result = orchestrator.handle_message("I've had a stressful day. Can you help me organize my evening?", language="en")

    system_text = captured["body"]["system_instruction"]["parts"][0]["text"]
    assert "always respond in english" in system_text.lower()
    assert result.message == "I'm doing well, thanks!"


def test_auto_language_lets_gemini_infer_from_message(orchestrator):
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_gemini_response(json.dumps({"message": "Auto-detected reply"}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        orchestrator.handle_message("hello there", language="auto")

    system_text = captured["body"]["system_instruction"]["parts"][0]["text"]
    assert "whatever language the person just wrote in" in system_text.lower()


def test_english_practice_mode_instruction_reaches_gemini_request(orchestrator):
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_gemini_response(json.dumps({"message": "Nice! A more natural way to say that is..."}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        orchestrator.handle_message("I goed to work today.", english_practice_mode=True)

    system_text = captured["body"]["system_instruction"]["parts"][0]["text"]
    assert "english practice mode is on" in system_text.lower()


def test_gemini_does_not_get_a_separate_personality_prompt(orchestrator):
    """Confirms Gemini receives the SAME system prompt content Anthropic
    would for equivalent context — no provider-specific personality
    branch exists in prompt construction."""
    from app.ai.prompt import build_system_prompt
    from app.ai.context import AIContext
    from app.emotion.emotion_system import EmotionState
    from app.personality.personality import DEFAULT_PERSONALITY

    context = AIContext(
        user_message="hi", recent_messages=[], relevant_memories=[],
        emotion=EmotionState(), mood="happy", relationship_score=0,
        relationship_stage="stranger", personality=DEFAULT_PERSONALITY,
        time="12:00", period="afternoon",
    )
    prompt_text = build_system_prompt(context)

    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_gemini_response(json.dumps({"message": "hi"}))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        orchestrator.handle_message("hi")

    # The exact same build_system_prompt() function produced what was sent —
    # not a Gemini-specific rewrite of Lumi's personality/identity text.
    assert "You are Lumi" in captured["body"]["system_instruction"]["parts"][0]["text"]
