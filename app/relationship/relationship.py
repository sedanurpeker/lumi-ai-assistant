"""
Relationship / friendship progression.

Rules (see project spec section 9):
- The score never decreases on its own — being away never "costs" the user
  anything. It only grows through interaction.
- Stage is derived from the score, not stored separately, so it can never
  drift out of sync.
"""

from __future__ import annotations

from dataclasses import dataclass

# Points awarded per action. Kept centralized so the "how do I get closer to
# Lumi" logic lives in exactly one place.
INTERACTION_POINTS = {
    "feed": 1,
    "play": 2,
    "sleep": 0,
    "talk": 3,
}

STAGE_THRESHOLDS = (
    (100, "best_friend"),
    (50, "close_friend"),
    (25, "friend"),
    (10, "companion"),
    (0, "stranger"),
)

STAGE_LABELS = {
    "stranger": "Stranger",
    "companion": "Companion",
    "friend": "Friend",
    "close_friend": "Close Friend",
    "best_friend": "Best Friend",
}


def stage_for_score(score: int) -> str:
    for threshold, stage in STAGE_THRESHOLDS:
        if score >= threshold:
            return stage
    return "stranger"


@dataclass
class Relationship:
    score: int = 0

    @property
    def stage(self) -> str:
        return stage_for_score(self.score)

    @property
    def stage_label(self) -> str:
        return STAGE_LABELS[self.stage]

    def register_interaction(self, action: str) -> "Relationship":
        points = INTERACTION_POINTS.get(action, 0)
        return Relationship(score=self.score + points)
