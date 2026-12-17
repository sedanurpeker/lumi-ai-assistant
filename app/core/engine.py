"""
LumiEngine: the core of the companion, deliberately independent of Flask,
SQLAlchemy, or any client. This is what lets the same logic run behind a
web API today and a desktop client later without rewriting anything here.

Persistence and transport are handled by the caller (app/services). This
module only knows about plain dataclasses and datetimes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from app.emotion.emotion_system import (
    EmotionState,
    apply_decay,
    apply_action as apply_emotion_action,
    compute_baseline_mood,
    ACTION_EFFECTS,
    ACTION_TRANSIENT_MOOD,
    ACTION_ANIMATION,
)
from app.personality.personality import Personality, DEFAULT_PERSONALITY
from app.relationship.relationship import Relationship
from app.core.time_context import get_time_period

# "talk" stays a valid action (see emotion_system.py) but is applied by
# ConversationOrchestrator per chat turn, not exposed as a Home button.
# feed/play/sleep are optional, secondary companion interactions — not a
# game loop, the product's primary feature is conversation (see README).
ALLOWED_ACTIONS = tuple(ACTION_EFFECTS.keys())
HOME_ACTIONS = ("feed", "play", "sleep")


@dataclass
class LumiSnapshot:
    """Everything a client needs to render Lumi at a point in time."""

    emotion: EmotionState
    relationship: Relationship
    mood: str
    time: str
    hour: int
    period: str
    last_action_animation: Optional[str] = None

    def as_dict(self) -> dict:
        d = self.emotion.as_dict()
        d.update(
            {
                "relationship_score": self.relationship.score,
                "relationship_stage": self.relationship.stage,
                "relationship_stage_label": self.relationship.stage_label,
                "mood": self.mood,
                "time": self.time,
                "hour": self.hour,
                "period": self.period,
                "action_animation": self.last_action_animation,
            }
        )
        return d


class LumiEngine:
    """
    Pure in-memory engine for a single Lumi instance. The service layer is
    responsible for loading state into this engine and persisting it back
    out after each call — the engine itself never touches a database.
    """

    def __init__(
        self,
        emotion: Optional[EmotionState] = None,
        relationship: Optional[Relationship] = None,
        personality: Personality = DEFAULT_PERSONALITY,
        last_update: Optional[datetime] = None,
        transient_mood: Optional[str] = None,
        transient_mood_expires_at: Optional[datetime] = None,
        tick_seconds: int = 300,
    ):
        self.emotion = emotion or EmotionState()
        self.relationship = relationship or Relationship()
        self.personality = personality
        self.last_update = last_update or datetime.now()
        self.transient_mood = transient_mood
        self.transient_mood_expires_at = transient_mood_expires_at
        self.tick_seconds = tick_seconds
        self.last_action_animation: Optional[str] = None

    def tick(self, now: Optional[datetime] = None) -> None:
        """Advance passive decay based on elapsed real time."""
        now = now or datetime.now()
        elapsed = (now - self.last_update).total_seconds()

        if elapsed < self.tick_seconds:
            return

        ticks = int(elapsed // self.tick_seconds)
        self.emotion = apply_decay(self.emotion, ticks)
        self.last_update = now

    def apply_action(self, action: str, now: Optional[datetime] = None) -> None:
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"Unknown action: {action}")

        now = now or datetime.now()
        self.tick(now)  # catch up on decay before applying the action

        self.emotion = apply_emotion_action(self.emotion, action)
        self.relationship = self.relationship.register_interaction(action)
        self.last_action_animation = ACTION_ANIMATION.get(action)

        mood, duration_seconds = ACTION_TRANSIENT_MOOD[action]
        self.transient_mood = mood
        self.transient_mood_expires_at = now.fromtimestamp(
            now.timestamp() + duration_seconds
        )
        self.last_update = now

    def current_mood(self, now: Optional[datetime] = None) -> str:
        now = now or datetime.now()
        if self.transient_mood and self.transient_mood_expires_at and now < self.transient_mood_expires_at:
            return self.transient_mood
        return compute_baseline_mood(self.emotion)

    def snapshot(self, now: Optional[datetime] = None) -> LumiSnapshot:
        now = now or datetime.now()
        self.tick(now)
        return LumiSnapshot(
            emotion=self.emotion,
            relationship=self.relationship,
            mood=self.current_mood(now),
            time=now.strftime("%H:%M"),
            hour=now.hour,
            period=get_time_period(now),
            last_action_animation=self.last_action_animation,
        )
