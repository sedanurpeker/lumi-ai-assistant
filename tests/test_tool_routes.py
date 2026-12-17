"""
Route-level tool tests. The shipped app never uses FakeAIProvider (it's
test-only, see app/ai/providers/fake_provider.py), but these tests need a
provider that reliably decides to call a tool without a live Anthropic
key — so, exactly like the orchestrator unit tests, a FakeAIProvider is
substituted into app.extensions after create_app() builds the real app.
Everything downstream of that substitution — AIContextBuilder,
ConversationOrchestrator, ToolRegistry, the real BrowserTool/TimerTool/
FileSearchTool, persistence, and the HTTP response shape — is the actual
production code path, unmodified.
"""

from unittest.mock import patch

import pytest

from app import create_app
from app.config import Config
from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.tools.models import ToolCallRequest


@pytest.fixture
def client_with_fake_ai(tmp_path):
    db_path = tmp_path / "test_tool_routes.db"
    config = Config(database_url=f"sqlite:///{db_path}", debug=True, tick_seconds=300)
    app = create_app(config)
    app.config["TESTING"] = True

    fake = FakeAIProvider(response=LumiAIResponse(message="Sure, one moment..."))
    app.extensions["ai_primary_provider"] = fake
    app.extensions["ai_fallback_provider"] = app.extensions["ai_fallback_provider"]  # unchanged, still real fallback

    with app.test_client() as c:
        yield c, fake


def test_browser_tool_executes_through_real_http_route(client_with_fake_ai):
    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"}),
    )

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        resp = client.post("/api/conversation/message", json={"content": "Open github.com"})

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["tool_activity"] is not None
    assert data["tool_activity"]["tool"] == "browser.open_url"
    assert data["tool_activity"]["success"] is True
    assert "github" in data["tool_activity"]["summary"]
    # The follow-up call reuses the same FakeAIProvider (canned message),
    # so the final reply is whatever it was configured to say — the point
    # here is just that no raw tool JSON leaked into it.
    assert "success" not in data["message"].lower()
    assert "{" not in data["message"]


def test_timer_tool_creates_a_real_persisted_timer(client_with_fake_ai):
    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="timer.create", arguments={"duration_minutes": 25, "label": "Focus session"}),
    )

    resp = client.post("/api/conversation/message", json={"content": "25 dakika odaklanalım"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["tool_activity"]["tool"] == "timer.create"
    assert data["tool_activity"]["success"] is True

    timers = client.get("/api/timers").get_json()
    assert len(timers) == 1
    assert timers[0]["label"] == "Focus session"
    assert timers[0]["remaining_seconds"] > 0


def test_unknown_tool_request_rejected_safely_over_http(client_with_fake_ai):
    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="I'll take care of that.",
        tool_call=ToolCallRequest(tool="shell.execute", arguments={"cmd": "rm -rf /"}),
    )

    resp = client.post("/api/conversation/message", json={"content": "do something dangerous"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["tool_activity"] is None
    assert data["message"] != "I'll take care of that."
    assert "nothing was changed" in data["message"]


def test_invalid_tool_arguments_rejected_safely_over_http(client_with_fake_ai):
    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="On it.",
        tool_call=ToolCallRequest(tool="browser.open_url", arguments={}),  # missing required url
    )

    resp = client.post("/api/conversation/message", json={"content": "open something"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["tool_activity"] is None
    assert data["message"] != "On it."
    assert "nothing was changed" in data["message"]


def test_invalid_url_scheme_rejected_over_http(client_with_fake_ai):
    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="browser.open_url", arguments={"url": "javascript:alert(1)"}),
    )

    resp = client.post("/api/conversation/message", json={"content": "open this"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["tool_activity"]["success"] is False
