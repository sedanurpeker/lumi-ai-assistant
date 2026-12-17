"""
AIContext: the structured object handed to an AIProvider. Everything a
response needs to be personality-, emotion-, relationship-, memory-, and
time-aware — and nothing else. No raw DB rows, no entire conversation
history, no full memory table.

AIContextBuilder is the only place that decides *how much* context is
enough (requirement 13: token/context budgeting). Counts, not real token
counting, for v1 — simple, debuggable, and easy to tighten later once
real usage data exists.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from app.emotion.emotion_system import EmotionState
from app.memory.models import MemoryRecord
from app.memory.working_memory import ConversationTurn
from app.personality.personality import Personality, DEFAULT_PERSONALITY

DEFAULT_MAX_RECENT_MESSAGES = 6
DEFAULT_MAX_RELEVANT_MEMORIES = 4
DEFAULT_MAX_ACTIVE_GOALS = 2  # guaranteed-included regardless of query relevance, see build()

# "auto" means: mirror whatever language the person just wrote in. "tr"/"en"
# force a fixed reply language regardless of input language. This is the
# entire bilingual mechanism — no separate translation system, no language
# detection library; the LLM already does both of those better than a
# bolted-on classifier would, per the "do not build a second AI system"
# instruction.
VALID_LANGUAGES = ("auto", "en", "tr")
DEFAULT_LANGUAGE = "auto"


@dataclass
class AIContext:
    user_message: str
    recent_messages: List[ConversationTurn]
    relevant_memories: List[MemoryRecord]
    emotion: EmotionState
    mood: str
    relationship_score: int
    relationship_stage: str
    personality: Personality
    time: str
    period: str
    language: str = DEFAULT_LANGUAGE
    english_practice_mode: bool = False
    available_tools_description: str = ""  # from ToolRegistry.describe_for_prompt(); empty = no tools offered
    tool_result_summary: Optional[str] = None  # set only for the follow-up call after a tool ran


class AIContextBuilder:
    """
    Depends on the same services routes already use — ConversationService,
    MemoryService, LumiService — plus the static Personality model. No
    Flask import anywhere in this file.
    """

    def __init__(
        self,
        conversation_service,
        memory_service,
        lumi_service,
        max_recent_messages: int = DEFAULT_MAX_RECENT_MESSAGES,
        max_relevant_memories: int = DEFAULT_MAX_RELEVANT_MEMORIES,
        max_active_goals: int = DEFAULT_MAX_ACTIVE_GOALS,
    ):
        self.conversation_service = conversation_service
        self.memory_service = memory_service
        self.lumi_service = lumi_service
        self.max_recent_messages = max_recent_messages
        self.max_relevant_memories = max_relevant_memories
        self.max_active_goals = max_active_goals

    def build(
        self,
        user_message: str,
        user_id: str = "local",
        language: str = DEFAULT_LANGUAGE,
        english_practice_mode: bool = False,
        available_tools_description: str = "",
    ) -> AIContext:
        if language not in VALID_LANGUAGES:
            language = DEFAULT_LANGUAGE

        conversation = self.conversation_service.get_or_create_active_conversation(user_id)
        recent = self.conversation_service.get_recent_messages(
            conversation.id, limit=self.max_recent_messages
        )

        # Relevance, not "everything" — this is the memory system doing its
        # job (requirement 2: memory retrieval must determine relevance,
        # not a prompt-stuffing dump of the whole table).
        relevant = self.memory_service.retrieve_relevant(
            user_message, user_id=user_id, top_k=self.max_relevant_memories
        )

        # Goals are long-lived context a personal assistant should keep in
        # mind even when the current message isn't obviously about them
        # ("what should I focus on today?" should surface a career goal
        # even without the word "goal" appearing) — a small, bounded,
        # importance-ranked addition on top of pure query relevance, not
        # an unbounded dump of every goal ever stated.
        relevant = self._merge_active_goals(relevant, user_id)

        snapshot = self.lumi_service.get_snapshot()
        emotion = EmotionState(
            happiness=snapshot["happiness"],
            energy=snapshot["energy"],
            hunger=snapshot["hunger"],
            social_need=snapshot["social_need"],
            stress=snapshot["stress"],
        )

        return AIContext(
            user_message=user_message,
            recent_messages=recent,
            relevant_memories=relevant,
            emotion=emotion,
            mood=snapshot["mood"],
            relationship_score=snapshot["relationship_score"],
            relationship_stage=snapshot["relationship_stage"],
            personality=DEFAULT_PERSONALITY,
            time=snapshot["time"],
            period=snapshot["period"],
            language=language,
            english_practice_mode=english_practice_mode,
            available_tools_description=available_tools_description,
        )

    def _merge_active_goals(self, relevant: List[MemoryRecord], user_id: str) -> List[MemoryRecord]:
        if self.max_active_goals <= 0:
            return relevant

        already_included_ids = {m.id for m in relevant}
        goals = self.memory_service.list_memories(user_id=user_id, memory_type="goal", include_archived=False)
        goals = [g for g in goals if g.id not in already_included_ids]
        goals.sort(key=lambda g: g.importance, reverse=True)

        return relevant + goals[: self.max_active_goals]
