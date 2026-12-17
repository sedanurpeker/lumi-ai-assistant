"""
Route-level permission tests, using the same FakeAIProvider-injection
technique as tests/test_tool_routes.py (Phase 6) — no live Anthropic key
available, so the "AI decision" step is stubbed while every other piece
(real HTTP routes, real orchestrator, real PermissionManager, real
ToolRegistry, real DB) is the actual production code path.
"""

import pytest

from app import create_app
from app.config import Config
from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.tools.models import ToolCallRequest


@pytest.fixture
def client_with_fake_ai(tmp_path):
    db_path = tmp_path / "test_permission_routes.db"
    config = Config(database_url=f"sqlite:///{db_path}", debug=True, tick_seconds=300)
    app = create_app(config)
    app.config["TESTING"] = True

    fake = FakeAIProvider(response=LumiAIResponse(message="Sure, one moment..."))
    app.extensions["ai_primary_provider"] = fake

    with app.test_client() as c:
        yield c, fake


def test_medium_risk_tool_request_returns_permission_required(client_with_fake_ai, tmp_path, monkeypatch):
    from pathlib import Path

    downloads_home = tmp_path / "home0"
    (downloads_home / "Downloads").mkdir(parents=True)
    (downloads_home / "Downloads" / "a.pdf").write_text("data")
    monkeypatch.setattr(Path, "home", lambda: downloads_home)

    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="file.rename", arguments={"root": "downloads", "path": "a.pdf", "new_name": "b.pdf"}),
    )

    resp = client.post("/api/conversation/message", json={"content": "rename a.pdf to b.pdf"})
    assert resp.status_code == 200
    data = resp.get_json()

    assert data["tool_activity"] is None
    assert data["permission_required"] is not None
    assert data["permission_required"]["tool"] == "file.rename"
    assert data["permission_required"]["risk"] == "medium"
    assert "token" in data["permission_required"]


def test_approve_nonexistent_token_returns_404(client_with_fake_ai):
    client, _ = client_with_fake_ai
    resp = client.post("/api/conversation/permission/totally-fake-token/approve")
    assert resp.status_code == 404


def test_deny_nonexistent_token_returns_404(client_with_fake_ai):
    client, _ = client_with_fake_ai
    resp = client.post("/api/conversation/permission/totally-fake-token/deny")
    assert resp.status_code == 404


def test_approve_real_token_executes_and_returns_result(client_with_fake_ai, tmp_path, monkeypatch):
    import os
    downloads_home = tmp_path / "home"
    (downloads_home / "Downloads").mkdir(parents=True)
    (downloads_home / "Downloads" / "a.pdf").write_text("data")
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(downloads_home) if p == "~" else p)

    client, fake = client_with_fake_ai
    # Use the app's real default_allowed_roots via Path.home() — patch Path.home for this test's process
    from pathlib import Path
    monkeypatch.setattr(Path, "home", lambda: downloads_home)

    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="file.rename", arguments={"root": "downloads", "path": "a.pdf", "new_name": "b.pdf"}),
    )
    resp = client.post("/api/conversation/message", json={"content": "rename a.pdf to b.pdf"})
    token = resp.get_json()["permission_required"]["token"]

    fake._response = LumiAIResponse(message="Renamed it!")
    approve_resp = client.post(f"/api/conversation/permission/{token}/approve")
    assert approve_resp.status_code == 200
    data = approve_resp.get_json()

    assert data["tool_activity"] is not None
    assert data["tool_activity"]["success"] is True
    assert (downloads_home / "Downloads" / "b.pdf").exists()


def test_reused_token_returns_409(client_with_fake_ai, tmp_path, monkeypatch):
    from pathlib import Path
    downloads_home = tmp_path / "home2"
    (downloads_home / "Downloads").mkdir(parents=True)
    (downloads_home / "Downloads" / "a.pdf").write_text("data")
    monkeypatch.setattr(Path, "home", lambda: downloads_home)

    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="file.rename", arguments={"root": "downloads", "path": "a.pdf", "new_name": "b.pdf"}),
    )
    resp = client.post("/api/conversation/message", json={"content": "rename it"})
    token = resp.get_json()["permission_required"]["token"]

    client.post(f"/api/conversation/permission/{token}/approve")
    second = client.post(f"/api/conversation/permission/{token}/approve")
    assert second.status_code == 409


def test_deny_then_approve_returns_409(client_with_fake_ai, tmp_path, monkeypatch):
    from pathlib import Path
    downloads_home = tmp_path / "home3"
    (downloads_home / "Downloads").mkdir(parents=True)
    (downloads_home / "Downloads" / "a.pdf").write_text("data")
    monkeypatch.setattr(Path, "home", lambda: downloads_home)

    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="file.rename", arguments={"root": "downloads", "path": "a.pdf", "new_name": "b.pdf"}),
    )
    resp = client.post("/api/conversation/message", json={"content": "rename it"})
    token = resp.get_json()["permission_required"]["token"]

    deny_resp = client.post(f"/api/conversation/permission/{token}/deny")
    assert deny_resp.status_code == 200

    approve_resp = client.post(f"/api/conversation/permission/{token}/approve")
    assert approve_resp.status_code == 409
    assert (downloads_home / "Downloads" / "a.pdf").exists()  # untouched


def test_low_risk_tool_unaffected_by_permission_system(client_with_fake_ai):
    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="timer.create", arguments={"duration_minutes": 5}),
    )
    resp = client.post("/api/conversation/message", json={"content": "5 minute timer"})
    data = resp.get_json()
    assert data["permission_required"] is None
    assert data["tool_activity"] is not None
    assert data["tool_activity"]["success"] is True


def test_approve_endpoint_ignores_any_request_body(client_with_fake_ai, tmp_path, monkeypatch):
    """The approve route takes only the token from the URL path — it
    never reads a request body at all, so there is structurally no way
    for the frontend to smuggle a different tool name, different
    arguments, or a different target path alongside the approval. This
    test sends an adversarial body and confirms the ORIGINAL stored
    request is what actually executes, completely ignoring the payload."""
    from pathlib import Path

    downloads_home = tmp_path / "home_redirect_test"
    (downloads_home / "Downloads").mkdir(parents=True)
    (downloads_home / "Downloads" / "a.pdf").write_text("original file")
    (downloads_home / "Downloads" / "secret.txt").write_text("must not be touched")
    monkeypatch.setattr(Path, "home", lambda: downloads_home)

    client, fake = client_with_fake_ai
    fake._response = LumiAIResponse(
        message="",
        tool_call=ToolCallRequest(tool="file.rename", arguments={"root": "downloads", "path": "a.pdf", "new_name": "a-renamed.pdf"}),
    )
    resp = client.post("/api/conversation/message", json={"content": "rename a.pdf"})
    token = resp.get_json()["permission_required"]["token"]

    fake._response = LumiAIResponse(message="Renamed it!")
    # Adversarial payload: tries to redirect the approval to a completely
    # different file and a different tool entirely.
    adversarial_body = {
        "tool": "file.rename",
        "arguments": {"root": "downloads", "path": "secret.txt", "new_name": "exfiltrated.txt"},
    }
    approve_resp = client.post(f"/api/conversation/permission/{token}/approve", json=adversarial_body)

    assert approve_resp.status_code == 200
    # The ORIGINAL file was renamed, not the one named in the adversarial body.
    assert (downloads_home / "Downloads" / "a-renamed.pdf").exists()
    # The file referenced only in the adversarial body was never touched.
    assert (downloads_home / "Downloads" / "secret.txt").exists()
    assert not (downloads_home / "Downloads" / "exfiltrated.txt").exists()
