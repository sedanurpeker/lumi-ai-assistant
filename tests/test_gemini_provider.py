"""
Mocked-HTTP tests for GeminiProvider. No live Gemini API key is used or
required here — every test constructs a fake urllib response matching
Gemini's real documented shape (candidates[0].content.parts[0].text,
promptFeedback.blockReason, finishReason, etc.) and confirms
GeminiProvider parses it correctly or fails gracefully. This is
"Gemini HTTP integration verified with mocked API responses" — NOT
"live Gemini API verified"; see README's Phase 10 section for the
distinction and for whether a live key was available when this project
was built.
"""

import json
import urllib.error
from unittest.mock import patch, MagicMock

import pytest

from app.ai.provider import AIProviderError
from app.ai.providers.gemini_provider import GeminiProvider, DEFAULT_MODEL


def _mock_response(payload: dict):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(payload).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None
    return mock_resp


def _gemini_text_payload(text: str) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


def test_provider_requires_api_key():
    with pytest.raises(AIProviderError):
        GeminiProvider(api_key="")


def test_provider_default_model():
    provider = GeminiProvider(api_key="fake-test-key")
    assert provider.model == DEFAULT_MODEL


def test_generate_response_parses_successful_reply():
    provider = GeminiProvider(api_key="fake-test-key")
    reply_json = json.dumps({"message": "Merhaba! Nasılsın?", "emotional_expression": "happy"})
    payload = _gemini_text_payload(reply_json)

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        from app.ai.context import AIContext
        from app.emotion.emotion_system import EmotionState
        from app.personality.personality import DEFAULT_PERSONALITY

        context = AIContext(
            user_message="merhaba", recent_messages=[], relevant_memories=[],
            emotion=EmotionState(), mood="happy", relationship_score=0,
            relationship_stage="stranger", personality=DEFAULT_PERSONALITY,
            time="12:00", period="afternoon",
        )
        result = provider.generate_response(context)

    assert result.message == "Merhaba! Nasılsın?"
    assert result.emotional_expression == "happy"


def test_generate_response_parses_tool_call():
    """Confirms the shared prompted-JSON protocol works end-to-end for
    Gemini exactly as it does for Anthropic — no Gemini-specific
    tool-call parsing exists or is needed."""
    provider = GeminiProvider(api_key="fake-test-key")
    reply_json = json.dumps({
        "message": "",
        "tool_call": {"tool": "browser.open_url", "arguments": {"url": "https://github.com"}},
    })
    payload = _gemini_text_payload(reply_json)

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        from app.ai.context import AIContext
        from app.emotion.emotion_system import EmotionState
        from app.personality.personality import DEFAULT_PERSONALITY

        context = AIContext(
            user_message="open github", recent_messages=[], relevant_memories=[],
            emotion=EmotionState(), mood="happy", relationship_score=0,
            relationship_stage="stranger", personality=DEFAULT_PERSONALITY,
            time="12:00", period="afternoon",
        )
        result = provider.generate_response(context)

    assert result.tool_call is not None
    assert result.tool_call.tool == "browser.open_url"
    assert result.tool_call.arguments == {"url": "https://github.com"}


def test_sends_correct_request_shape():
    provider = GeminiProvider(api_key="fake-test-key", model="gemini-3.5-flash-lite", temperature=0.5, max_tokens=200)
    captured = {}

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _mock_response(_gemini_text_payload(json.dumps({"message": "hi"})))

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=fake_urlopen):
        provider._call("system prompt text", "user prompt text", max_tokens=200)

    assert captured["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert "x-goog-api-key" in captured["headers"] or "X-goog-api-key" in captured["headers"]
    assert captured["body"]["system_instruction"]["parts"][0]["text"] == "system prompt text"
    assert captured["body"]["contents"][0]["parts"][0]["text"] == "user prompt text"
    assert captured["body"]["generationConfig"]["temperature"] == 0.5
    assert captured["body"]["generationConfig"]["maxOutputTokens"] == 200


def test_authentication_error_raises_ai_provider_error():
    provider = GeminiProvider(api_key="invalid-key")
    http_error = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        code=401, msg="Unauthorized", hdrs=None,
        fp=MagicMock(read=lambda: b'{"error": {"message": "API key not valid"}}'),
    )
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=http_error):
        with pytest.raises(AIProviderError) as exc_info:
            provider._call("sys", "user", 100)
    assert "401" in str(exc_info.value)


def test_forbidden_error_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    http_error = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        code=403, msg="Forbidden", hdrs=None, fp=MagicMock(read=lambda: b'{"error": "forbidden"}'),
    )
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=http_error):
        with pytest.raises(AIProviderError) as exc_info:
            provider._call("sys", "user", 100)
    assert "403" in str(exc_info.value)


def test_rate_limit_error_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    http_error = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        code=429, msg="Too Many Requests", hdrs=None, fp=MagicMock(read=lambda: b'{"error": "rate limited"}'),
    )
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=http_error):
        with pytest.raises(AIProviderError) as exc_info:
            provider._call("sys", "user", 100)
    assert "429" in str(exc_info.value)


def test_timeout_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=TimeoutError()):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_network_failure_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    with patch(
        "app.ai.providers.gemini_provider.urllib.request.urlopen",
        side_effect=urllib.error.URLError("no route to host"),
    ):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_malformed_json_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    mock_resp = MagicMock()
    mock_resp.read.return_value = b"not valid json{{{"
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=mock_resp):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_no_candidates_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    payload = {"candidates": []}
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_blocked_prompt_reports_block_reason():
    provider = GeminiProvider(api_key="fake-key")
    payload = {"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        with pytest.raises(AIProviderError) as exc_info:
            provider._call("sys", "user", 100)
    assert "SAFETY" in str(exc_info.value)


def test_missing_content_raises_ai_provider_error():
    """The finishReason=MAX_TOKENS/SAFETY case — a candidate can exist
    with no content field at all."""
    provider = GeminiProvider(api_key="fake-key")
    payload = {"candidates": [{"finishReason": "SAFETY"}]}
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        with pytest.raises(AIProviderError) as exc_info:
            provider._call("sys", "user", 100)
    assert "SAFETY" in str(exc_info.value)


def test_missing_parts_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    payload = {"candidates": [{"content": {}}]}
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_empty_text_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    payload = _gemini_text_payload("   ")
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_malformed_candidate_type_raises_ai_provider_error():
    provider = GeminiProvider(api_key="fake-key")
    payload = {"candidates": ["not a dict"]}
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)


def test_extract_memories_delegates_to_shared_validation():
    provider = GeminiProvider(api_key="fake-key")
    reply = json.dumps([{"memory_type": "preference", "content": "The user likes tea", "importance": 0.5, "confidence": 0.8}])
    payload = _gemini_text_payload(reply)

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_response(payload)):
        candidates = provider.extract_memories("I like tea")

    assert len(candidates) == 1
    assert candidates[0].content == "The user likes tea"


def _http_error(code: int):
    return urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models/x:generateContent",
        code=code, msg="err", hdrs=None,
        fp=MagicMock(read=lambda: b'{"error": {"status": "UNAVAILABLE"}}'),
    )


def test_transient_503_is_retried_then_succeeds():
    provider = GeminiProvider(api_key="k", retry_delays=(0, 0))
    ok = _mock_response(_gemini_text_payload("merhaba"))
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen",
               side_effect=[_http_error(503), _http_error(503), ok]) as mocked:
        assert provider._call("sys", "user", 100) == "merhaba"
    assert mocked.call_count == 3


def test_persistent_503_gives_up_after_retries_with_clear_error():
    provider = GeminiProvider(api_key="k", retry_delays=(0, 0))
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen",
               side_effect=lambda *a, **kw: (_ for _ in ()).throw(_http_error(503))) as mocked:
        with pytest.raises(AIProviderError) as exc_info:
            provider._call("sys", "user", 100)
    assert "503" in str(exc_info.value)
    assert mocked.call_count == 3  # 1 try + 2 retries


@pytest.mark.parametrize("code", [400, 401, 403, 404, 429])
def test_non_transient_errors_are_not_retried(code):
    provider = GeminiProvider(api_key="k", retry_delays=(0, 0))
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen",
               side_effect=lambda *a, **kw: (_ for _ in ()).throw(_http_error(code))) as mocked:
        with pytest.raises(AIProviderError):
            provider._call("sys", "user", 100)
    assert mocked.call_count == 1
