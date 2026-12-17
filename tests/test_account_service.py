import pytest

from app.database.db import make_session_factory, init_db
from app.services.lumi_service import LumiService
from app.services.memory_service import MemoryService
from app.services.conversation_service import ConversationService
from app.services.account_service import forget_everything


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_account.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "lumi": LumiService(session),
        "memory": MemoryService(session),
        "conversation": ConversationService(session),
    }
    session_factory.remove()


def test_forget_everything_deletes_memories(services):
    services["memory"].create_memory("test fact", "semantic")
    services["memory"].create_memory("another fact", "goal", dedupe=False)

    result = forget_everything(services["lumi"], services["memory"], services["conversation"])

    assert result.memories_deleted == 2
    assert services["memory"].list_memories() == []


def test_forget_everything_deletes_conversations(services):
    conversation = services["conversation"].start_new_conversation()
    services["conversation"].add_message(conversation.id, "user", "hello")
    services["conversation"].add_message(conversation.id, "lumi", "hi there")

    result = forget_everything(services["lumi"], services["memory"], services["conversation"])

    assert result.conversations_deleted == 1
    # a fresh conversation is created on next access, but it has no messages
    fresh = services["conversation"].get_or_create_active_conversation()
    assert services["conversation"].get_recent_messages(fresh.id) == []


def test_forget_everything_resets_lumi_state(services):
    services["lumi"].perform_action("play")
    before = services["lumi"].get_snapshot()
    assert before["relationship_score"] > 0

    result = forget_everything(services["lumi"], services["memory"], services["conversation"])

    assert result.lumi_snapshot["relationship_score"] == 0


def test_forget_everything_with_nothing_to_delete_is_safe(services):
    result = forget_everything(services["lumi"], services["memory"], services["conversation"])
    assert result.memories_deleted == 0
    assert result.conversations_deleted == 0
