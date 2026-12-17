from unittest.mock import patch

import pytest

from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.lumi_service import LumiService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.tools.registry import ToolRegistry
from app.tools.browser import BrowserTool
from app.tools.models import ToolCallRequest


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_phase7_integration.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
    }
    session_factory.remove()


def make_orchestrator(services, primary=None, fallback=None, tool_registry=None):
    fallback = fallback or DeterministicFallbackProvider()
    primary = primary if primary is not None else fallback
    return ConversationOrchestrator(
        conversation_service=services["conversation"],
        memory_service=services["memory"],
        lumi_service=services["lumi"],
        primary_provider=primary,
        fallback_provider=fallback,
        tool_registry=tool_registry,
    )


def test_normal_chat_still_works(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Hi there!"))
    orchestrator = make_orchestrator(services, primary=fake)
    result = orchestrator.handle_message("Hello Lumi")
    assert result.message == "Hi there!"


def test_meaningful_statement_creates_memory(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Got it!"))
    orchestrator = make_orchestrator(services, primary=fake)
    result = orchestrator.handle_message("Remember that I have a dentist appointment on Friday.")
    assert len(result.created_memories) >= 1


def test_ordinary_conversation_does_not_create_memory(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="It's sunny today."))
    orchestrator = make_orchestrator(services, primary=fake)
    result = orchestrator.handle_message("What's the weather like?")
    assert result.created_memories == []


def test_memory_retrieval_affects_ai_context(services):
    services["memory"].create_memory("The user is building a portfolio website", "semantic")

    captured_context = {}

    class CapturingProvider(FakeAIProvider):
        def generate_response(self, context):
            captured_context["memories"] = [m.content for m in context.relevant_memories]
            return LumiAIResponse(message="Sure!")

    orchestrator = make_orchestrator(services, primary=CapturingProvider())
    orchestrator.handle_message("How's the portfolio project going?")

    assert any("portfolio" in c.lower() for c in captured_context["memories"])


def test_secret_like_content_does_not_crash_conversation(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Noted."))
    orchestrator = make_orchestrator(services, primary=fake)
    result = orchestrator.handle_message("Remember that my api_key=aB3xK9pQmN7vLz2Y")
    assert result.message == "Noted."
    assert result.created_memories == []


def test_superseded_memories_handled_correctly_in_conversation(services):
    services["memory"].create_memory("The user prefers/likes: frontend development", "preference", dedupe=False)

    fake = FakeAIProvider(response=LumiAIResponse(message="Got it, updated!"))
    orchestrator = make_orchestrator(services, primary=fake)
    result = orchestrator.handle_message("I've realized I prefer backend development.")

    assert result.message == "Got it, updated!"
    preferences = services["memory"].list_memories(memory_type="preference")
    superseded = [p for p in preferences if p.metadata.get("superseded_by_id")]
    assert len(superseded) == 1


def test_tool_system_still_works(services):
    registry = ToolRegistry()
    registry.register(BrowserTool())

    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    followup_response = LumiAIResponse(message="Opened it!")

    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else followup_response

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, primary=SequencedProvider(), tool_registry=registry)
        result = orchestrator.handle_message("Open github.com")

    assert result.tool_activity is not None
    assert result.message == "Opened it!"


def test_tool_calls_do_not_automatically_become_memories(services):
    registry = ToolRegistry()
    registry.register(BrowserTool())

    tool_call = ToolCallRequest(tool="browser.open_url", arguments={"url": "https://github.com"})
    first_response = LumiAIResponse(message="", tool_call=tool_call)
    followup_response = LumiAIResponse(message="Opened it!")

    call_count = {"n": 0}

    class SequencedProvider(FakeAIProvider):
        def generate_response(self, context):
            call_count["n"] += 1
            return first_response if call_count["n"] == 1 else followup_response

    with patch("app.tools.browser.webbrowser.open", return_value=True):
        orchestrator = make_orchestrator(services, primary=SequencedProvider(), tool_registry=registry)
        result = orchestrator.handle_message("GitHub'ı aç.")

    assert result.created_memories == []


def test_fallback_provider_conversation_still_uses_semantic_retrieval_gracefully(services):
    """Even with no real AI (fallback path), memory retrieval must not
    crash — it just runs keyword-only (no embedding provider configured
    in this test), which is the honest degraded state."""
    services["memory"].create_memory("The user likes tea", "preference")
    orchestrator = make_orchestrator(services)
    result = orchestrator.handle_message("hello")
    assert result.message.strip() != ""


def test_explicit_high_confidence_memory_in_conversation(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Noted."))
    orchestrator = make_orchestrator(services, primary=fake)

    orchestrator.handle_message("Remember that I prefer backend development.")
    explicit = services["memory"].list_memories(memory_type="semantic")
    assert len(explicit) >= 1
    assert explicit[0].confidence >= 0.7
