import pytest
from unittest.mock import patch

from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.services.lumi_service import LumiService
from app.services.memory_service import MemoryService
from app.tools.registry import ToolRegistry
from app.tools.browser import BrowserTool
from app.tools.models import ToolCallRequest


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_orchestrator_tools.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
    }
    session_factory.remove()


@pytest.fixture
def registry_with_browser():
    registry = ToolRegistry()
    registry.register(BrowserTool())
    return registry


def make_orchestrator(services, primary, registry=None, fallback=None):
    fallback = fallback or DeterministicFallbackProvider()
    return ConversationOrchestrator(
        conversation_service=services["conversation"],
        memory_service=services["memory"],
        lumi_service=services["lumi"],
        primary_provider=primary,
        fallback_provider=fallback,
        tool_registry=registry,
    )


# ---------------------------------------------------------------- normal chat unaffected

def test_normal_chat_without_tool_call_still_works(services, registry_with_browser):
    fake = FakeAIProvider(response=LumiAIResponse(message="Hi there, no tools needed."))
    orchestrator = make_orchestrator(services, fake, registry=registry_with_browser)

    result = orchestrator.handle_message("Hello Lumi")

    assert result.message == "Hi there, no tools needed."
    assert result.tool_activity is None


def test_orchestrator_works_with_no_registry_at_all(services):
    """Tool-calling is entirely optional infrastructure — the orchestrator
    must keep working for callers that don't pass a registry (e.g. if a
    future caller wants a tool-free conversation)."""
    fake = FakeAIProvider(response=LumiAIResponse(message="Still works."))
    orchestrator = make_orchestrator(services, fake, registry=None)

    result = orchestrator.handle_message("Hello")
    assert result.message == "Still works."
    assert result.tool_activity is None


# ---------------------------------------------------------------- tool call detected & executed

def test_tool_call_is_detected_and_executed(services, registry_with_browser):
    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    followup_response = LumiAIResponse(message="Done, I opened GitHub for you! 💜")

    # FakeAIProvider returns the same canned response every call by default;
    # to simulate "first call requests a tool, second call gives the real
    # reply" we need call-count-aware behavior.
    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else followup_response

    provider = SequencedProvider()

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, provider, registry=registry_with_browser)
        result = orchestrator.handle_message("Can you open github.com?")

    assert result.message == "Done, I opened GitHub for you! 💜"
    assert result.tool_activity is not None
    assert result.tool_activity.tool == "browser.open_url"
    assert result.tool_activity.success is True
    assert call_count["n"] == 2  # one to decide the tool, one for the natural reply


def test_tool_result_never_shown_as_raw_json(services, registry_with_browser):
    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    followup_response = LumiAIResponse(message="Opened it for you!")

    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else followup_response

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, SequencedProvider(), registry=registry_with_browser)
        result = orchestrator.handle_message("Open github.com")

    assert "success" not in result.message.lower()
    assert "{" not in result.message
    assert result.message == "Opened it for you!"


# ---------------------------------------------------------------- graceful failure paths

def test_unknown_tool_rejected_safely(services, registry_with_browser):
    bad_call = ToolCallRequest(tool="shell.execute", arguments={"cmd": "rm -rf /"})
    fake = FakeAIProvider(response=LumiAIResponse(message="I'll handle that.", tool_call=bad_call))

    orchestrator = make_orchestrator(services, fake, registry=registry_with_browser)
    result = orchestrator.handle_message("do something dangerous")

    # Never crashes; falls back to the plain message, no tool activity shown
    # Rejected request: the model's own success-sounding message must NOT be shown.
    assert result.message != "I'll handle that."
    assert "nothing was changed" in result.message
    assert result.tool_activity is None


def test_invalid_tool_arguments_rejected_safely(services, registry_with_browser):
    bad_call = ToolCallRequest(tool="browser.open_url", arguments={})  # missing required "url"
    fake = FakeAIProvider(response=LumiAIResponse(message="On it.", tool_call=bad_call))

    orchestrator = make_orchestrator(services, fake, registry=registry_with_browser)
    result = orchestrator.handle_message("open something")

    assert result.message != "On it."
    assert "nothing was changed" in result.message
    assert result.tool_activity is None


def test_tool_execution_failure_still_produces_a_reply(services, registry_with_browser):
    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    followup_response = LumiAIResponse(message="Hmm, that didn't work — no browser available.")

    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else followup_response

    with patch("app.tools.browser.webbrowser.open", return_value=False):  # tool itself fails
        orchestrator = make_orchestrator(services, SequencedProvider(), registry=registry_with_browser)
        result = orchestrator.handle_message("open github")

    assert result.tool_activity is not None
    assert result.tool_activity.success is False
    assert result.message.strip() != ""  # still a real reply, not empty
    assert result.message == "Hmm, that didn't work — no browser available."


def test_empty_followup_message_falls_back_to_tool_summary(services, registry_with_browser):
    """Regression test: if the follow-up AI call returns a technically
    successful but blank message, the orchestrator must not try to persist
    an empty Lumi message (which used to raise inside ConversationService)."""
    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    empty_followup = LumiAIResponse(message="")

    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else empty_followup

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, SequencedProvider(), registry=registry_with_browser)
        result = orchestrator.handle_message("open github")

    assert result.message.strip() != ""
    assert "opened" in result.message.lower()


def test_followup_ai_failure_falls_back_to_tool_summary(services, registry_with_browser):
    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)

    call_count = {"n": 0}

    class FlakyProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return first_response
            from app.ai.provider import AIProviderError

            raise AIProviderError("simulated failure on the follow-up call")

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, FlakyProvider(), registry=registry_with_browser)
        result = orchestrator.handle_message("open github")

    # The tool itself succeeded even though the follow-up AI call failed —
    # the person should still hear that it worked, not see an error.
    assert result.tool_activity.success is True
    assert result.message.strip() != ""
    assert "opened" in result.message.lower()


# ---------------------------------------------------------------- fallback provider never calls tools

def test_fallback_provider_never_triggers_tool_call(services, registry_with_browser):
    failing_primary = FakeAIProvider(raise_on_generate=True)
    orchestrator = make_orchestrator(services, failing_primary, registry=registry_with_browser)

    result = orchestrator.handle_message("open github.com")

    assert result.used_fallback is True
    assert result.tool_activity is None  # fallback has no language understanding to request tools


# ---------------------------------------------------------------- memory isolation from tool calls

def test_tool_triggering_message_does_not_become_a_memory(services, registry_with_browser):
    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    followup_response = LumiAIResponse(message="Opened it!")

    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else followup_response

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, SequencedProvider(), registry=registry_with_browser)
        result = orchestrator.handle_message("GitHub'ı aç.")

    assert result.created_memories == []
