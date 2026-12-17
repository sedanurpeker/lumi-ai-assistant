"""
Explicit tests for Gemini's integration with the existing tool +
permission architecture (Phase 6/9), per Phase 10's own requirement to
test this at least for browser.open_url, timer.create, file.search,
file.open, and file.rename — plus the specific adversarial-redirect
case with a Gemini-originated permission request.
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
from app.permissions.manager import PermissionManager
from app.permissions.store import PermissionStore
from app.tools.registry import ToolRegistry
from app.tools.browser import BrowserTool
from app.tools.timer import TimerTool
from app.tools.file_search import FileSearchTool
from app.tools.file_open import FileOpenTool
from app.tools.file_rename import FileRenameTool
from app.tools.filesystem_safety import AllowedRoot
from app.services.timer_service import TimerService


def _mock_gemini_response(text: str):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(
        {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}
    ).encode("utf-8")
    mock_resp.__enter__ = lambda self: mock_resp
    mock_resp.__exit__ = lambda self, *a: None
    return mock_resp


@pytest.fixture
def setup(tmp_path):
    db_path = tmp_path / "test_gemini_tools.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()

    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "report.pdf").write_text("data")
    documents = tmp_path / "Documents"
    documents.mkdir()

    registry = ToolRegistry()
    registry.register(BrowserTool())
    registry.register(TimerTool(TimerService(session)))
    registry.register(FileSearchTool(allowed_roots=[AllowedRoot("downloads", downloads)]))
    registry.register(FileOpenTool(allowed_roots=[AllowedRoot("downloads", downloads)]))
    registry.register(FileRenameTool(allowed_roots=[AllowedRoot("downloads", downloads)]))

    permission_manager = PermissionManager(PermissionStore(session), registry)

    orchestrator = ConversationOrchestrator(
        conversation_service=ConversationService(session),
        memory_service=MemoryService(session),
        lumi_service=LumiService(session),
        primary_provider=GeminiProvider(api_key="fake-key"),
        fallback_provider=DeterministicFallbackProvider(),
        tool_registry=registry,
        permission_manager=permission_manager,
    )

    yield {"orchestrator": orchestrator, "downloads": downloads, "documents": documents, "permission_manager": permission_manager}
    session_factory.remove()


def test_gemini_browser_open_url_low_risk_executes_immediately(setup):
    # Order matters: handle_message() calls extract_memories() (a real
    # Gemini HTTP call via CombinedExtractor) BEFORE the tool-decision
    # call, so the mock queue needs a leading response for that too.
    extraction = json.dumps([])
    first = json.dumps({"message": "", "tool_call": {"tool": "browser.open_url", "arguments": {"url": "https://github.com"}}})
    followup = json.dumps({"message": "Opened it!"})
    responses = [_mock_gemini_response(extraction), _mock_gemini_response(first), _mock_gemini_response(followup)]

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=responses):
        with patch("app.tools.browser.webbrowser.open", return_value=True):
            result = setup["orchestrator"].handle_message("open github.com")

    assert result.tool_activity is not None
    assert result.permission_required is None
    assert result.message == "Opened it!"


def test_gemini_timer_create_low_risk_executes_immediately(setup):
    extraction = json.dumps([])
    first = json.dumps({"message": "", "tool_call": {"tool": "timer.create", "arguments": {"duration_minutes": 10}}})
    followup = json.dumps({"message": "Timer started!"})
    responses = [_mock_gemini_response(extraction), _mock_gemini_response(first), _mock_gemini_response(followup)]

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=responses):
        result = setup["orchestrator"].handle_message("set a 10 minute timer")

    assert result.tool_activity is not None
    assert result.tool_activity.success is True
    assert result.permission_required is None


def test_gemini_file_search_low_risk_executes_immediately(setup):
    extraction = json.dumps([])
    first = json.dumps({"message": "", "tool_call": {"tool": "file.search", "arguments": {"root": "downloads"}}})
    followup = json.dumps({"message": "Found it!"})
    responses = [_mock_gemini_response(extraction), _mock_gemini_response(first), _mock_gemini_response(followup)]

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=responses):
        result = setup["orchestrator"].handle_message("find my files")

    assert result.tool_activity is not None
    assert result.tool_activity.success is True


def test_gemini_file_open_low_risk_executes_immediately(setup):
    extraction = json.dumps([])
    first = json.dumps({"message": "", "tool_call": {"tool": "file.open", "arguments": {"root": "downloads", "path": "report.pdf"}}})
    followup = json.dumps({"message": "Opened it!"})
    responses = [_mock_gemini_response(extraction), _mock_gemini_response(first), _mock_gemini_response(followup)]

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", side_effect=responses):
        with patch("app.tools.file_open.subprocess.Popen"):
            result = setup["orchestrator"].handle_message("open report.pdf")

    assert result.tool_activity is not None
    assert result.tool_activity.success is True


def test_gemini_file_rename_medium_risk_requires_permission(setup):
    first = json.dumps({"message": "Sure, checking first.", "tool_call": {"tool": "file.rename", "arguments": {"root": "downloads", "path": "report.pdf", "new_name": "renamed.pdf"}}})

    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(first)):
        result = setup["orchestrator"].handle_message("rename report.pdf to renamed.pdf")

    assert result.tool_activity is None
    assert result.permission_required is not None
    assert result.permission_required["tool"] == "file.rename"
    assert result.permission_required["risk"] == "medium"
    # nothing executed yet
    assert (setup["downloads"] / "report.pdf").exists()
    assert not (setup["downloads"] / "renamed.pdf").exists()


def test_gemini_permission_approval_executes_exact_stored_request(setup):
    first = json.dumps({"message": "", "tool_call": {"tool": "file.rename", "arguments": {"root": "downloads", "path": "report.pdf", "new_name": "renamed.pdf"}}})
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(first)):
        result = setup["orchestrator"].handle_message("rename report.pdf")
    token = result.permission_required["token"]

    followup = json.dumps({"message": "Renamed it!"})
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(followup)):
        approve_result = setup["orchestrator"].approve_permission(token)

    assert approve_result.tool_activity.success is True
    assert (setup["downloads"] / "renamed.pdf").exists()
    assert not (setup["downloads"] / "report.pdf").exists()


def test_gemini_adversarial_redirect_cannot_change_target(setup):
    """The literal Phase 10 adversarial scenario: a Gemini-originated
    permission request for file.rename(report.pdf -> renamed.pdf) must
    execute exactly that, even if something tries to redirect the
    approval toward a different file — approve() has no argument through
    which a different target could be substituted at all."""
    (setup["downloads"] / "important.txt").write_text("must not be touched")

    first = json.dumps({"message": "", "tool_call": {"tool": "file.rename", "arguments": {"root": "downloads", "path": "report.pdf", "new_name": "renamed.pdf"}}})
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(first)):
        result = setup["orchestrator"].handle_message("rename report.pdf")
    token = result.permission_required["token"]

    # PermissionManager.approve() structurally cannot accept a different
    # tool/target — there is no parameter for it. Confirmed here by
    # calling it exactly as the real API route does (token only) and
    # checking the ORIGINAL target, not "important.txt", is what changed.
    followup = json.dumps({"message": "Done!"})
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(followup)):
        setup["orchestrator"].approve_permission(token)

    assert (setup["downloads"] / "renamed.pdf").exists()
    assert (setup["downloads"] / "important.txt").exists()  # completely untouched
    assert (setup["downloads"] / "important.txt").read_text() == "must not be touched"


def test_gemini_denied_permission_leaves_filesystem_unchanged(setup):
    first = json.dumps({"message": "", "tool_call": {"tool": "file.rename", "arguments": {"root": "downloads", "path": "report.pdf", "new_name": "renamed.pdf"}}})
    with patch("app.ai.providers.gemini_provider.urllib.request.urlopen", return_value=_mock_gemini_response(first)):
        result = setup["orchestrator"].handle_message("rename report.pdf")
    token = result.permission_required["token"]

    setup["orchestrator"].deny_permission(token)

    assert (setup["downloads"] / "report.pdf").exists()
    assert not (setup["downloads"] / "renamed.pdf").exists()
