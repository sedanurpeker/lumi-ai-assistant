"""
Personality model.

For now this is a fixed trait set describing "who Lumi is" — it does not
change per request. It exists as its own module because Phase 5 (AI layer)
will use these traits to shape tone/prompt style, and Phase 21 tests need
something stable to assert against. Traits only evolve deliberately and
slowly (future: small nudges tied to long-term relationship milestones),
never randomly.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Personality:
    name: str = "Lumi"
    warmth: float = 0.8         # how affectionate/caring the tone is
    playfulness: float = 0.7    # how often it jokes / suggests play
    curiosity: float = 0.6      # how often it asks about the user's activities
    humor_level: float = 0.5    # how often jokes/wordplay show up
    energy_level: float = 0.6   # baseline expressiveness, independent of EmotionState.energy

    def as_dict(self) -> dict:
        return asdict(self)


DEFAULT_PERSONALITY = Personality()
