import pytest

from app.ai.provider import LumiAIResponse
from app.ai.providers.fake_provider import FakeAIProvider
from app.ai.providers.fallback_provider import DeterministicFallbackProvider
from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.conversation_orchestrator import ConversationOrchestrator
from app.services.lumi_service import LumiService
from app.services.memory_service import MemoryService


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_orchestrator.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "session": session,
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


# ---------------------------------------------------------------- happy path

def test_handle_message_persists_both_turns(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Hey there!"))
    orchestrator = make_orchestrator(services, primary=fake)

    result = orchestrator.handle_message("Hi Lumi")

    assert result.message == "Hey there!"
    conversation = services["conversation"].get_or_create_active_conversation()
    turns = services["conversation"].get_recent_messages(conversation.id)
    assert [t.role for t in turns] == ["user", "lumi"]
    assert turns[0].content == "Hi Lumi"
    assert turns[1].content == "Hey there!"


def test_handle_message_uses_primary_provider_when_it_succeeds(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="from primary"))
    orchestrator = make_orchestrator(services, primary=fake)

    result = orchestrator.handle_message("hello")

    assert result.used_fallback is False
    assert result.provider_name == "fake"


def test_handle_message_reports_mood_and_relationship_stage(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="hi"))
    orchestrator = make_orchestrator(services, primary=fake)

    result = orchestrator.handle_message("hello")

    assert result.mood in ("happy", "excited", "sleepy", "sad", "stressed", "lonely")
    assert result.relationship_stage in ("stranger", "companion", "friend", "close_friend", "best_friend")


def test_handle_message_reports_relationship_score(services):
    """Regression test: the chat response must carry the numeric
    relationship_score, not just the stage label, so the frontend can
    render the progress bar without a second round-trip (Phase 4 bug)."""
    fake = FakeAIProvider(response=LumiAIResponse(message="hi"))
    orchestrator = make_orchestrator(services, primary=fake)

    services["lumi"].perform_action("talk")  # relationship_score becomes 3
    result = orchestrator.handle_message("hello")

    assert isinstance(result.relationship_score, int)
    assert result.relationship_score >= 3


# ---------------------------------------------------------------- extraction integration

def test_handle_message_creates_memory_from_extractable_content(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="Got it!"))
    orchestrator = make_orchestrator(services, primary=fake)

    result = orchestrator.handle_message("Remember that I have a dentist appointment on Friday.")

    assert len(result.created_memories) >= 1
    assert any("dentist" in m.content for m in result.created_memories)


def test_handle_message_creates_memory_from_ai_response_candidates(services):
    fake = FakeAIProvider(
        response=LumiAIResponse(message="Nice!", memory_candidates=["The user just adopted a cat"])
    )
    orchestrator = make_orchestrator(services, primary=fake)

    result = orchestrator.handle_message("I just adopted a cat!")

    assert any("adopted a cat" in m.content for m in result.created_memories)


def test_ai_response_memory_candidates_go_through_validated_creation(services):
    """A malformed candidate from the AI must not crash the conversation."""
    fake = FakeAIProvider(response=LumiAIResponse(message="hi", memory_candidates=["   "]))  # blank after strip
    orchestrator = make_orchestrator(services, primary=fake)

    result = orchestrator.handle_message("hello")
    assert result.message == "hi"  # no crash


# ---------------------------------------------------------------- failure / fallback (requirement 11)

def test_handle_message_falls_back_when_primary_fails(services):
    failing_provider = FakeAIProvider(raise_on_generate=True)
    fallback = DeterministicFallbackProvider()
    orchestrator = make_orchestrator(services, primary=failing_provider, fallback=fallback)

    result = orchestrator.handle_message("hello")

    assert result.used_fallback is True
    assert result.provider_name == "fallback"
    assert result.message.strip() != ""  # still a usable reply


def test_handle_message_still_persists_conversation_on_fallback(services):
    failing_provider = FakeAIProvider(raise_on_generate=True)
    orchestrator = make_orchestrator(services, primary=failing_provider, fallback=DeterministicFallbackProvider())

    orchestrator.handle_message("hello")

    conversation = services["conversation"].get_or_create_active_conversation()
    turns = services["conversation"].get_recent_messages(conversation.id)
    assert len(turns) == 2  # user + fallback reply, both still saved


# ---------------------------------------------------------------- missing API key / no AI configured

def test_orchestrator_with_only_fallback_provider_still_works(services):
    """This is the 'no AI_API_KEY set' scenario: primary IS fallback."""
    orchestrator = make_orchestrator(services)  # primary defaults to fallback

    result = orchestrator.handle_message("hello Lumi")

    assert result.provider_name == "fallback"
    assert result.used_fallback is False  # it succeeded on the first try, no fallback needed
    assert result.message.strip() != ""


def test_llm_extraction_disabled_when_no_real_provider_configured(services):
    orchestrator = make_orchestrator(services)  # primary is fallback
    assert orchestrator._llm_extraction_enabled is False


def test_llm_extraction_enabled_when_real_provider_configured(services):
    fake = FakeAIProvider()
    orchestrator = make_orchestrator(services, primary=fake)
    assert orchestrator._llm_extraction_enabled is True


# ---------------------------------------------------------------- persistence across multiple turns

def test_multiple_messages_build_conversation_history(services):
    fake = FakeAIProvider(response=LumiAIResponse(message="ok"))
    orchestrator = make_orchestrator(services, primary=fake)

    orchestrator.handle_message("first message")
    orchestrator.handle_message("second message")

    conversation = services["conversation"].get_or_create_active_conversation()
    turns = services["conversation"].get_recent_messages(conversation.id)
    assert len(turns) == 4  # 2 user + 2 lumi turns
