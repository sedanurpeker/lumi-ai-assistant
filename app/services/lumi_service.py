"""
LumiService: the only place that knows about both the database and the
core engine. Routes call this; nothing else touches the DB session or the
engine's internals directly. This is what keeps app/core reusable for a
future desktop client without modification.
"""

from __future__ import annotations

from datetime import datetime

from app.core.engine import LumiEngine, ALLOWED_ACTIONS
from app.emotion.emotion_system import EmotionState
from app.relationship.relationship import Relationship
from app.models.db_models import LumiStateModel, InteractionLog

DEFAULT_USER_ID = "local"


class LumiService:
    def __init__(self, session, tick_seconds: int = 300):
        self.session = session
        self.tick_seconds = tick_seconds

    def _get_or_create_row(self) -> LumiStateModel:
        row = (
            self.session.query(LumiStateModel)
            .filter_by(user_id=DEFAULT_USER_ID)
            .one_or_none()
        )
        if row is None:
            row = LumiStateModel(user_id=DEFAULT_USER_ID)
            self.session.add(row)
            self.session.commit()
        return row

    def _engine_from_row(self, row: LumiStateModel) -> LumiEngine:
        return LumiEngine(
            emotion=EmotionState(
                happiness=row.happiness,
                energy=row.energy,
                hunger=row.hunger,
                social_need=row.social_need,
                stress=row.stress,
            ),
            relationship=Relationship(score=row.relationship_score),
            last_update=row.last_update,
            transient_mood=row.transient_mood,
            transient_mood_expires_at=row.transient_mood_expires_at,
            tick_seconds=self.tick_seconds,
        )

    def _save_engine_to_row(self, engine: LumiEngine, row: LumiStateModel) -> None:
        row.happiness = engine.emotion.happiness
        row.energy = engine.emotion.energy
        row.hunger = engine.emotion.hunger
        row.social_need = engine.emotion.social_need
        row.stress = engine.emotion.stress
        row.relationship_score = engine.relationship.score
        row.transient_mood = engine.transient_mood
        row.transient_mood_expires_at = engine.transient_mood_expires_at
        row.last_update = engine.last_update
        self.session.commit()

    def get_snapshot(self) -> dict:
        row = self._get_or_create_row()
        engine = self._engine_from_row(row)
        snapshot = engine.snapshot()
        self._save_engine_to_row(engine, row)
        return snapshot.as_dict()

    def perform_action(self, action: str) -> dict:
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"Unknown action: {action}")

        row = self._get_or_create_row()
        engine = self._engine_from_row(row)

        now = datetime.now()
        engine.apply_action(action, now)
        snapshot = engine.snapshot(now)

        self._save_engine_to_row(engine, row)
        self.session.add(InteractionLog(user_id=DEFAULT_USER_ID, action=action, timestamp=now))
        self.session.commit()

        return snapshot.as_dict()

    def reset(self) -> dict:
        """Settings-panel 'Reset Lumi' control: returns Lumi's emotional
        state and relationship back to their starting point. Does NOT
        touch memories or conversation history — those are a separate,
        explicit "Forget Everything" control (see
        app/services/account_service.py) so resetting Lumi's mood doesn't
        silently erase what she remembers."""
        row = (
            self.session.query(LumiStateModel)
            .filter_by(user_id=DEFAULT_USER_ID)
            .one_or_none()
        )
        if row is not None:
            self.session.delete(row)
            self.session.commit()

        return self.get_snapshot()  # recreates a fresh default row
