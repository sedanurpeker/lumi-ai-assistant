import pytest

from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.memory_pipeline import process_user_message


@pytest.fixture
def session(tmp_path):
    db_path = tmp_path / "test_conversation.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    yield session_factory()
    session_factory.remove()


def test_get_or_create_active_conversation_creates_once(session):
    service = ConversationService(session)
    c1 = service.get_or_create_active_conversation()
    c2 = service.get_or_create_active_conversation()
    assert c1.id == c2.id


def test_add_message_persists_and_orders_chronologically(session):
    service = ConversationService(session)
    conversation = service.start_new_conversation()

    service.add_message(conversation.id, "user", "Hello Lumi")
    service.add_message(conversation.id, "lumi", "Hi there!")
    service.add_message(conversation.id, "user", "How are you?")

    turns = service.get_recent_messages(conversation.id)
    assert [t.content for t in turns] == ["Hello Lumi", "Hi there!", "How are you?"]
    assert turns[0].role == "user"
    assert turns[1].role == "lumi"


def test_add_message_rejects_invalid_role(session):
    service = ConversationService(session)
    conversation = service.start_new_conversation()
    with pytest.raises(ValueError):
        service.add_message(conversation.id, "system", "hi")


def test_add_message_rejects_empty_content(session):
    service = ConversationService(session)
    conversation = service.start_new_conversation()
    with pytest.raises(ValueError):
        service.add_message(conversation.id, "user", "   ")


def test_get_recent_messages_respects_limit(session):
    service = ConversationService(session)
    conversation = service.start_new_conversation()
    for i in range(10):
        service.add_message(conversation.id, "user", f"message {i}")

    turns = service.get_recent_messages(conversation.id, limit=3)
    assert len(turns) == 3
    assert turns[-1].content == "message 9"  # most recent, still chronological order
    assert turns[0].timestamp is not None  # populated for the chat UI (Phase 4)


def test_conversation_history_is_not_long_term_memory(session):
    """Sending a plain message that matches no extraction pattern should be
    stored as conversation history but must NOT create a long-term memory."""
    conversation_service = ConversationService(session)
    memory_service = MemoryService(session)

    result = process_user_message(conversation_service, memory_service, "What's the weather like?")

    assert result.created_memories == []
    conversation = conversation_service.get_or_create_active_conversation()
    turns = conversation_service.get_recent_messages(conversation.id)
    assert len(turns) == 1  # the message WAS stored as conversation history
    assert turns[0].content == "What's the weather like?"


def test_message_with_extractable_content_creates_memory_and_history(session):
    conversation_service = ConversationService(session)
    memory_service = MemoryService(session)

    result = process_user_message(
        conversation_service, memory_service, "Remember that my sister's birthday is in July."
    )

    assert len(result.created_memories) == 1
    assert "sister's birthday" in result.created_memories[0].content

    conversation = conversation_service.get_or_create_active_conversation()
    turns = conversation_service.get_recent_messages(conversation.id)
    assert len(turns) == 1  # still just one conversation message, not duplicated into history


def test_working_memory_includes_recent_messages_and_relevant_memories(session):
    conversation_service = ConversationService(session)
    memory_service = MemoryService(session)

    process_user_message(conversation_service, memory_service, "I'm working on a portfolio website.")
    result = process_user_message(conversation_service, memory_service, "How should I structure the portfolio?")

    wm = result.working_memory.as_dict()
    assert len(wm["recent_messages"]) == 2
    assert any("portfolio" in m["content"] for m in wm["relevant_memories"])
