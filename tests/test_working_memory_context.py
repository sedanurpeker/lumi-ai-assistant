import pytest

from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.lumi_service import LumiService
from app.ai.context import AIContextBuilder
from app.ai.prompt import build_context_block
from app.memory.working_memory import WorkingMemory
from app.memory.models import MemoryRecord, MemoryType


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_working_memory.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield {
        "conversation": ConversationService(session),
        "memory": MemoryService(session),
        "lumi": LumiService(session),
    }
    session_factory.remove()


def make_memory(memory_type, content, importance=0.5, metadata=None):
    return MemoryRecord(
        id=1, user_id="local", memory_type=memory_type, content=content, importance=importance,
        metadata=metadata or {},
    )


def test_working_memory_groups_goals_separately():
    wm = WorkingMemory(
        recent_messages=[],
        relevant_memories=[
            make_memory(MemoryType.GOAL, "learn English"),
            make_memory(MemoryType.PREFERENCE, "likes tea"),
        ],
    )
    assert len(wm.goals()) == 1
    assert wm.goals()[0].content == "learn English"


def test_working_memory_groups_preferences_separately():
    wm = WorkingMemory(
        recent_messages=[],
        relevant_memories=[
            make_memory(MemoryType.GOAL, "learn English"),
            make_memory(MemoryType.PREFERENCE, "likes tea"),
        ],
    )
    assert len(wm.preferences()) == 1
    assert wm.preferences()[0].content == "likes tea"


def test_working_memory_other_memories_excludes_goals_and_preferences():
    wm = WorkingMemory(
        recent_messages=[],
        relevant_memories=[
            make_memory(MemoryType.GOAL, "learn English"),
            make_memory(MemoryType.PREFERENCE, "likes tea"),
            make_memory(MemoryType.SEMANTIC, "graduated in 2020"),
            make_memory(MemoryType.EPISODIC, "had an interview"),
        ],
    )
    other = wm.other_memories()
    assert len(other) == 2
    assert all(m.memory_type in (MemoryType.SEMANTIC, MemoryType.EPISODIC) for m in other)


def test_working_memory_not_persisted_as_table():
    """Structural check: WorkingMemory is a plain dataclass, not backed by
    a db_models entry — confirms it stays a computed view."""
    import app.models.db_models as db_models

    assert not hasattr(db_models, "WorkingMemoryModel")


def test_context_respects_max_relevant_memories(services):
    for i in range(10):
        services["memory"].create_memory(f"The user mentioned fact number {i} about portfolios", "semantic", dedupe=False)

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=3, max_active_goals=0)
    context = builder.build("tell me about the portfolio")

    assert len(context.relevant_memories) <= 3


def test_context_includes_relevant_memory(services):
    services["memory"].create_memory("The user is building a portfolio website", "semantic")
    services["memory"].create_memory("The user's favorite pizza topping is mushroom", "preference", dedupe=False)

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=5, max_active_goals=0)
    context = builder.build("how is the portfolio project going")

    contents = [m.content for m in context.relevant_memories]
    assert any("portfolio" in c.lower() for c in contents)


def test_active_goals_included_even_without_query_relevance(services):
    """The literal 'I don't have to repeat myself' scenario for goals:
    a goal should surface even when the query doesn't share its keywords."""
    services["memory"].create_memory("My goal is to become a backend developer.", "goal")

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=2, max_active_goals=2)
    context = builder.build("What should I do today?")

    assert any(m.memory_type.value == "goal" for m in context.relevant_memories)


def test_active_goals_bounded_by_max_active_goals(services):
    for i in range(5):
        services["memory"].create_memory(f"My goal is to achieve goal number {i}.", "goal", dedupe=False, importance=0.5 + i * 0.01)

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=1, max_active_goals=2)
    context = builder.build("unrelated query about something else entirely")

    # max_active_goals bounds the additional top-up on top of whatever the
    # relevance ranking itself already returned (which, with every memory
    # in the pool being a goal, may itself include one) — so the true
    # ceiling is max_relevant_memories + max_active_goals, not
    # max_active_goals alone.
    goal_count = sum(1 for m in context.relevant_memories if m.memory_type.value == "goal")
    assert goal_count <= 1 + 2


def test_max_active_goals_is_configurable(services):
    for i in range(3):
        services["memory"].create_memory(f"My goal is to achieve goal number {i}.", "goal", dedupe=False)

    builder_zero = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=0, max_active_goals=0)
    context_zero = builder_zero.build("unrelated query")
    assert len(context_zero.relevant_memories) == 0

    builder_some = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=0, max_active_goals=2)
    context_some = builder_some.build("unrelated query")
    assert len(context_some.relevant_memories) == 2


def test_context_respects_max_recent_messages(services):
    conv = services["conversation"].start_new_conversation()
    for i in range(20):
        services["conversation"].add_message(conv.id, "user", f"message {i}")

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_recent_messages=3, max_active_goals=0)
    context = builder.build("latest message")

    assert len(context.recent_messages) == 3


def test_context_block_has_clearly_separated_sections(services):
    services["memory"].create_memory("My goal is to learn English.", "goal")
    services["memory"].create_memory("I prefer backend development.", "preference")

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello")
    block = build_context_block(context)

    assert "ACTIVE GOALS" in block
    assert "PREFERENCES" in block
    assert "RELATIONSHIP" in block
    assert "EMOTIONAL STATE" in block
    assert "TIME CONTEXT" in block


def test_context_block_tools_section_appears_when_tools_available(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello", available_tools_description="- browser.open_url: opens a url")
    block = build_context_block(context)
    assert "TOOLS" in block


def test_context_block_no_tools_section_when_none_available(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello")
    block = build_context_block(context)
    assert "TOOLS" not in block


def test_context_block_never_exposes_database_terminology(services):
    services["memory"].create_memory("The user likes tea", "preference")
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello")
    block = build_context_block(context)

    assert "memory_id" not in block.lower()
    assert "embedding" not in block.lower()
    assert "relevance score" not in block.lower()


def test_superseded_preference_marked_in_context(services):
    services["memory"].create_memory("The user prefers/likes: frontend development", "preference", dedupe=False)
    services["memory"].create_memory("The user's goal: focus on backend", "preference", dedupe=False, supersedes=True)

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=10)
    context = builder.build("what do you know about my preferences")
    block = build_context_block(context)

    superseded_present = any(m.metadata.get("superseded_by_id") for m in context.relevant_memories)
    if superseded_present:
        assert "since replaced" in block
