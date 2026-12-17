import pytest

from app.ai.context import AIContextBuilder
from app.ai.prompt import build_context_block, build_system_prompt, build_user_prompt, _truncate
from app.database.db import make_session_factory, init_db
from app.services.conversation_service import ConversationService
from app.services.memory_service import MemoryService
from app.services.lumi_service import LumiService
from app.personality.personality import DEFAULT_PERSONALITY


@pytest.fixture
def services(tmp_path):
    db_path = tmp_path / "test_ai_context.db"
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


# ---------------------------------------------------------------- basic shape

def test_context_includes_personality_and_time(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello Lumi")

    assert context.personality == DEFAULT_PERSONALITY
    assert context.time
    assert context.period in ("morning", "afternoon", "evening", "night")


def test_context_includes_current_emotion_and_mood(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello")

    assert 0 <= context.emotion.happiness <= 100
    assert context.mood in ("happy", "excited", "sleepy", "sad", "stressed", "lonely")


def test_context_includes_relationship_state(services):
    services["lumi"].perform_action("talk")  # nudge relationship score up
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello")

    assert context.relationship_score >= 3
    assert context.relationship_stage in ("stranger", "companion", "friend", "close_friend", "best_friend")


# ---------------------------------------------------------------- memory relevance integration

def test_context_pulls_relevant_memories_not_everything(services):
    services["memory"].create_memory("The user is building a portfolio website", "semantic")
    services["memory"].create_memory("The user likes tea over coffee", "preference")

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("how's the portfolio going?")

    assert len(context.relevant_memories) >= 1
    assert context.relevant_memories[0].content.startswith("The user is building a portfolio")


# ---------------------------------------------------------------- budgeting (requirement 13)

def test_context_respects_max_recent_messages(services):
    conv = services["conversation"].start_new_conversation()
    for i in range(20):
        services["conversation"].add_message(conv.id, "user", f"message {i}")

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_recent_messages=3)
    context = builder.build("latest message")

    assert len(context.recent_messages) == 3


def test_context_respects_max_relevant_memories(services):
    for i in range(10):
        services["memory"].create_memory(f"The user mentioned fact number {i} about portfolios", "semantic", dedupe=False)

    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"], max_relevant_memories=2)
    context = builder.build("tell me about the portfolio")

    assert len(context.relevant_memories) <= 2


# ---------------------------------------------------------------- prompt construction / size limits

def test_truncate_respects_limit():
    long_text = "word " * 200
    truncated = _truncate(long_text, limit=50)
    assert len(truncated) <= 50


def test_truncate_leaves_short_text_untouched():
    assert _truncate("short") == "short"


def test_build_system_prompt_includes_anti_manipulation_rules(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello")
    prompt = build_system_prompt(context)
    assert "guilt" in prompt.lower()
    assert "abandoned" in prompt.lower()


def test_build_system_prompt_includes_language_instruction(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello", language="tr")
    prompt = build_system_prompt(context)
    assert "turkish" in prompt.lower() or "türkçe" in prompt.lower()


def test_build_system_prompt_includes_practice_instructions_when_enabled(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello", english_practice_mode=True)
    prompt = build_system_prompt(context)
    assert "english practice mode is on" in prompt.lower()


def test_build_system_prompt_omits_practice_instructions_when_disabled(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("hello", english_practice_mode=False)
    prompt = build_system_prompt(context)
    assert "english practice mode is on" not in prompt.lower()


def test_build_context_block_never_mentions_memory_mechanics(services):
    services["memory"].create_memory("The user is learning Spanish", "semantic")
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("how's Spanish going?")

    block = build_context_block(context)
    assert "memory id" not in block.lower()
    assert "retrieved" not in block.lower()


def test_build_context_block_truncates_long_memory_content(services):
    long_content = "The user said: " + ("x" * 1000)
    services["memory"].create_memory(long_content, "semantic")
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("tell me more")

    block = build_context_block(context)
    # no single line should balloon to the full 1000+ chars
    longest_line = max(len(line) for line in block.split("\n"))
    assert longest_line < 400


def test_build_user_prompt_includes_the_message(services):
    builder = AIContextBuilder(services["conversation"], services["memory"], services["lumi"])
    context = builder.build("what's the weather like")
    prompt = build_user_prompt(context)
    assert "what's the weather like" in prompt
