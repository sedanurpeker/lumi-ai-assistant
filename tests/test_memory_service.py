import pytest

from app.database.db import make_session_factory, init_db
from app.services.memory_service import MemoryService
from app.memory.models import InvalidMemoryError


@pytest.fixture
def session(tmp_path):
    db_path = tmp_path / "test_memory.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    yield session_factory()
    session_factory.remove()


# ---------------------------------------------------------------- creation

def test_create_memory_persists(session):
    service = MemoryService(session)
    record = service.create_memory("The user likes tea", "preference")

    assert record.id is not None
    assert record.content == "The user likes tea"
    assert record.memory_type.value == "preference"


def test_create_memory_rejects_invalid_type(session):
    service = MemoryService(session)
    with pytest.raises(InvalidMemoryError):
        service.create_memory("content", "not_a_real_type")


def test_create_memory_rejects_empty_content(session):
    service = MemoryService(session)
    with pytest.raises(InvalidMemoryError):
        service.create_memory("   ", "semantic")


def test_create_duplicate_reinforces_instead_of_duplicating(session):
    service = MemoryService(session)
    first = service.create_memory("The user likes tea", "preference", importance=0.4)
    second = service.create_memory("the user likes tea", "preference", importance=0.7)

    assert first.id == second.id  # same memory, strengthened
    assert len(service.list_memories(memory_type="preference")) == 1
    assert service.get_memory(first.id).importance == 0.7


def test_create_without_dedupe_allows_duplicates(session):
    service = MemoryService(session)
    service.create_memory("The user likes tea", "preference", dedupe=False)
    service.create_memory("The user likes tea", "preference", dedupe=False)

    assert len(service.list_memories(memory_type="preference")) == 2


# ---------------------------------------------------------------- retrieval

def test_retrieve_relevant_ranks_by_topic(session):
    service = MemoryService(session)
    service.create_memory("The user is building a portfolio website", "semantic")
    service.create_memory("The user likes tea over coffee", "preference")

    results = service.retrieve_relevant("how's the portfolio going?", mark_accessed=False)
    assert results[0].content.startswith("The user is building a portfolio")


def test_retrieve_relevant_marks_accessed_by_default(session):
    service = MemoryService(session)
    memory = service.create_memory("The user is learning Spanish", "semantic")
    assert memory.access_count == 0

    service.retrieve_relevant("Spanish learning progress")
    refreshed = service.get_memory(memory.id)
    assert refreshed.access_count == 1
    assert refreshed.last_accessed_at is not None


def test_retrieve_relevant_excludes_archived(session):
    service = MemoryService(session)
    memory = service.create_memory("The user is learning Spanish", "semantic")

    # force-archive directly for the test
    row = service._get_row(memory.id, "local")
    row.is_archived = True
    session.commit()

    results = service.retrieve_relevant("Spanish", mark_accessed=False)
    assert results == []


# ---------------------------------------------------------------- update

def test_update_memory_changes_content_and_importance(session):
    service = MemoryService(session)
    memory = service.create_memory("Old content", "semantic")

    updated = service.update_memory(memory.id, content="New content", importance=0.9)
    assert updated.content == "New content"
    assert updated.importance == 0.9


def test_update_memory_returns_none_for_missing_id(session):
    service = MemoryService(session)
    assert service.update_memory(9999, content="x") is None


def test_update_memory_rejects_invalid_importance(session):
    service = MemoryService(session)
    memory = service.create_memory("content", "semantic")
    with pytest.raises(InvalidMemoryError):
        service.update_memory(memory.id, importance=5.0)


# ---------------------------------------------------------------- deletion

def test_delete_memory_removes_it(session):
    service = MemoryService(session)
    memory = service.create_memory("Temporary fact", "semantic")

    assert service.delete_memory(memory.id) is True
    assert service.get_memory(memory.id) is None


def test_delete_memory_missing_id_returns_false(session):
    service = MemoryService(session)
    assert service.delete_memory(9999) is False


def test_clear_all_removes_everything_for_user(session):
    service = MemoryService(session)
    service.create_memory("Fact one", "semantic", dedupe=False)
    service.create_memory("Fact two", "semantic", dedupe=False)
    service.create_memory("Fact three", "goal", dedupe=False)

    deleted_count = service.clear_all()
    assert deleted_count == 3
    assert service.list_memories() == []


# ---------------------------------------------------------------- isolation

def test_memories_are_isolated_per_user(session):
    service = MemoryService(session)
    service.create_memory("Alice's fact", "semantic", user_id="alice")
    service.create_memory("Bob's fact", "semantic", user_id="bob")

    alice_memories = service.list_memories(user_id="alice")
    bob_memories = service.list_memories(user_id="bob")

    assert len(alice_memories) == 1
    assert len(bob_memories) == 1
    assert alice_memories[0].content == "Alice's fact"


def test_clear_all_only_affects_target_user(session):
    service = MemoryService(session)
    service.create_memory("Alice's fact", "semantic", user_id="alice")
    service.create_memory("Bob's fact", "semantic", user_id="bob")

    service.clear_all(user_id="alice")

    assert service.list_memories(user_id="alice") == []
    assert len(service.list_memories(user_id="bob")) == 1


# ---------------------------------------------------------------- lifecycle / pruning

def test_creating_beyond_cap_archives_oldest(session):
    service = MemoryService(session)
    from app.memory import lifecycle
    original_cap = lifecycle.MAX_ACTIVE_MEMORIES_PER_TYPE
    lifecycle.MAX_ACTIVE_MEMORIES_PER_TYPE = 3
    try:
        for i in range(5):
            service.create_memory(f"distinct fact number {i} xyz{i}", "semantic", dedupe=False)

        active = service.list_memories(memory_type="semantic", include_archived=False)
        all_memories = service.list_memories(memory_type="semantic", include_archived=True)

        assert len(active) == 3
        assert len(all_memories) == 5  # archived ones still exist, just excluded by default
    finally:
        lifecycle.MAX_ACTIVE_MEMORIES_PER_TYPE = original_cap
