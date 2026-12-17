import pytest

from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.lumi_service import LumiService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.permissions.manager import PermissionManager
from app.permissions.store import PermissionStore
from app.tools.registry import ToolRegistry
from app.tools.file_move import FileMoveTool
from app.tools.filesystem_safety import AllowedRoot
from app.tools.browser import BrowserTool
from app.tools.models import ToolCallRequest


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_orchestrator_permissions.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()

    # Explicit sandboxed roots, never the real home directory — a test
    # must not depend on the machine it happens to run on actually having
    # Downloads/Documents folders (this exact gap was found and fixed
    # during this phase's own verification: these tests silently passed
    # only because the sandbox's real home directory happened to have
    # those folders at the time, then broke the moment it didn't).
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "a.pdf").write_text("data")
    documents = tmp_path / "Documents"
    documents.mkdir()

    registry = ToolRegistry()
    registry.register(BrowserTool())
    registry.register(FileMoveTool(allowed_roots=[AllowedRoot("downloads", downloads), AllowedRoot("documents", documents)]))

    permission_manager = PermissionManager(PermissionStore(session), registry)

    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
        "registry": registry,
        "permission_manager": permission_manager,
    }
    session_factory.remove()


def make_orchestrator(services, primary):
    return ConversationOrchestrator(
        conversation_service=services["conversation"],
        memory_service=services["memory"],
        lumi_service=services["lumi"],
        primary_provider=primary,
        fallback_provider=DeterministicFallbackProvider(),
        tool_registry=services["registry"],
        permission_manager=services["permission_manager"],
    )


def test_low_risk_tool_still_executes_immediately(services):
    """Regression: Phase 6/7 LOW-risk behavior must be completely
    unaffected by the new permission gating."""
    from unittest.mock import patch

    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first = LumiAIResponse(message="", tool_call=tool_call)
    followup = LumiAIResponse(message="Opened it!")
    call_count = {"n": 0}

    class Sequenced(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first if call_count["n"] == 1 else followup

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, Sequenced())
        result = orchestrator.handle_message("open github")

    assert result.tool_activity is not None
    assert result.permission_required is None
    assert result.message == "Opened it!"


def test_medium_risk_tool_creates_permission_request_not_execute(services):
    tool_call = ToolCallRequest(tool="file.move", arguments={"root": "downloads", "path": "a.pdf", "destination_root": "documents"})
    fake = FakeAIProvider(response=LumiAIResponse(message="", tool_call=tool_call))

    orchestrator = make_orchestrator(services, fake)
    result = orchestrator.handle_message("move a.pdf to documents")

    assert result.tool_activity is None  # nothing executed
    assert result.permission_required is not None
    assert result.permission_required["tool"] == "file.move"
    assert result.permission_required["risk"] == "medium"


def test_permission_request_not_executed_until_approved(services):
    tool_call = ToolCallRequest(tool="file.move", arguments={"root": "downloads", "path": "a.pdf", "destination_root": "documents"})
    fake = FakeAIProvider(response=LumiAIResponse(message="", tool_call=tool_call))
    orchestrator = make_orchestrator(services, fake)

    result = orchestrator.handle_message("move a.pdf")
    token = result.permission_required["token"]

    # confirm nothing executed by checking the underlying request is still pending
    request = services["permission_manager"].store.get_by_token(token)
    assert request.status == "pending"


def test_approve_permission_executes_and_generates_followup(services, tmp_path):
    # A separate sandbox subdirectory (not "Downloads"/"Documents",
    # which the `services` fixture already created under this same
    # tmp_path) — avoids a FileExistsError collision between fixtures.
    from app.tools.filesystem_safety import AllowedRoot

    downloads = tmp_path / "approve_test_downloads"
    downloads.mkdir()
    (downloads / "a.pdf").write_text("data")
    documents = tmp_path / "approve_test_documents"
    documents.mkdir()

    registry = ToolRegistry()
    registry.register(FileMoveTool(allowed_roots=[AllowedRoot("downloads", downloads), AllowedRoot("documents", documents)]))
    permission_manager = PermissionManager(services["permission_manager"].store, registry)

    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"],
        memory_service=services["memory"],
        lumi_service=services["lumi"],
        primary_provider=FakeAIProvider(response=LumiAIResponse(message="Done, moved it!")),
        fallback_provider=DeterministicFallbackProvider(),
        tool_registry=registry,
        permission_manager=permission_manager,
    )

    tool_call = ToolCallRequest(tool="file.move", arguments={"root": "downloads", "path": "a.pdf", "destination_root": "documents"})
    orchestrator.primary_provider = FakeAIProvider(response=LumiAIResponse(message="", tool_call=tool_call))
    result = orchestrator.handle_message("move a.pdf to documents")
    token = result.permission_required["token"]

    orchestrator.primary_provider = FakeAIProvider(response=LumiAIResponse(message="Done, moved it!"))
    approve_result = orchestrator.approve_permission(token)

    assert approve_result.tool_activity is not None
    assert approve_result.tool_activity.success is True
    assert (documents / "a.pdf").exists()
    assert not (downloads / "a.pdf").exists()
    assert approve_result.message == "Done, moved it!"


def test_deny_permission_does_not_execute(services, tmp_path):
    from app.tools.filesystem_safety import AllowedRoot

    downloads = tmp_path / "deny_test_downloads"
    downloads.mkdir()
    (downloads / "a.pdf").write_text("data")
    documents = tmp_path / "deny_test_documents"
    documents.mkdir()

    registry = ToolRegistry()
    registry.register(FileMoveTool(allowed_roots=[AllowedRoot("downloads", downloads), AllowedRoot("documents", documents)]))
    permission_manager = PermissionManager(PermissionStore(services["permission_manager"].store.session), registry)

    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"],
        memory_service=services["memory"],
        lumi_service=services["lumi"],
        primary_provider=FakeAIProvider(response=LumiAIResponse(message="", tool_call=ToolCallRequest(
            tool="file.move", arguments={"root": "downloads", "path": "a.pdf", "destination_root": "documents"}
        ))),
        fallback_provider=DeterministicFallbackProvider(),
        tool_registry=registry,
        permission_manager=permission_manager,
    )

    result = orchestrator.handle_message("move a.pdf")
    token = result.permission_required["token"]

    deny_result = orchestrator.deny_permission(token)

    assert deny_result.tool_activity is None
    assert (downloads / "a.pdf").exists()  # untouched
    assert not (documents / "a.pdf").exists()


def test_unknown_tool_still_rejected_safely(services):
    tool_call = ToolCallRequest(tool="shell.execute", arguments={"cmd": "rm -rf /"})
    fake = FakeAIProvider(response=LumiAIResponse(message="I'll handle that.", tool_call=tool_call))
    orchestrator = make_orchestrator(services, fake)

    result = orchestrator.handle_message("do something dangerous")

    assert result.tool_activity is None
    assert result.permission_required is None
    assert result.message != "I'll handle that."
    assert "nothing was changed" in result.message


def test_permission_required_does_not_become_a_memory(services):
    tool_call = ToolCallRequest(tool="file.move", arguments={"root": "downloads", "path": "a.pdf", "destination_root": "documents"})
    fake = FakeAIProvider(response=LumiAIResponse(message="", tool_call=tool_call))
    orchestrator = make_orchestrator(services, fake)

    result = orchestrator.handle_message("Move a.pdf to Documents.")
    assert result.created_memories == []


def test_no_permission_manager_configured_medium_tool_falls_back_safely(services):
    """If somehow no PermissionManager is wired in, a medium-risk tool
    request must degrade gracefully, never execute anyway."""
    orchestrator = ConversationOrchestrator(
        conversation_service=services["conversation"],
        memory_service=services["memory"],
        lumi_service=services["lumi"],
        primary_provider=FakeAIProvider(response=LumiAIResponse(
            message="Sure.",
            tool_call=ToolCallRequest(tool="file.move", arguments={"root": "downloads", "path": "a.pdf", "destination_root": "documents"}),
        )),
        fallback_provider=DeterministicFallbackProvider(),
        tool_registry=services["registry"],
        permission_manager=None,
    )

    result = orchestrator.handle_message("move a.pdf")
    assert result.tool_activity is None
    assert result.permission_required is None


def test_invalid_tool_call_never_shows_models_success_claim(services):
    """Real-model finding: a rejected tool call surfaced the model's own
    'Tamamdır, hemen değiştiriyorum!' although nothing ran."""
    tool_call = ToolCallRequest(tool="file.move", arguments={"root": "desktop", "path": "a.pdf", "destination_root": "documents"})
    fake = FakeAIProvider(response=LumiAIResponse(message="Tamamdır, hemen değiştiriyorum!", tool_call=tool_call))

    result = make_orchestrator(services, fake).handle_message("dosyayı taşı")

    assert result.permission_required is None
    assert result.tool_activity is None
    assert "hemen değiştiriyorum" not in result.message
    assert "hiçbir şeyi değiştirmedim" in result.message  # Turkish user -> Turkish honest failure

    result_en = make_orchestrator(services, fake).handle_message("please move it")
    assert "nothing was changed" in result_en.message


def test_localized_folder_names_map_to_allowlisted_roots(services):
    tool_call = ToolCallRequest(
        tool="file.move",
        arguments={"root": "İndirilenler", "path": "a.pdf", "destination_root": "Belgeler"},
    )
    fake = FakeAIProvider(response=LumiAIResponse(message="", tool_call=tool_call))

    result = make_orchestrator(services, fake).handle_message("a.pdf dosyasını belgelere taşı")

    assert result.permission_required is not None
    assert result.permission_required["tool"] == "file.move"


def test_unknown_folder_names_are_still_rejected(services):
    tool_call = ToolCallRequest(tool="file.move", arguments={"root": "C:\\Windows", "path": "a.pdf", "destination_root": "documents"})
    fake = FakeAIProvider(response=LumiAIResponse(message="ok", tool_call=tool_call))

    result = make_orchestrator(services, fake).handle_message("move it")

    assert result.permission_required is None
