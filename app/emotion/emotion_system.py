"""
Deterministic emotion model for Lumi.

Design rules (see project spec section 8):
- Only dimensions that actually change behavior are modeled.
- All state transitions are pure functions of (current state, elapsed time,
  action) so the system stays debuggable and testable without a server.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict


def _clamp(value: float, lo: float = 0, hi: float = 100) -> float:
    return max(lo, min(hi, value))


@dataclass
class EmotionState:
    """
    Five dimensions, each with a concrete behavioral effect:

    happiness    -> overall mood baseline, drives "sad" state when low
    energy       -> drives "sleepy" state when low, recovers via sleep
    hunger       -> drives "sad/needy" state when high, recovers via feed
    social_need  -> grows while alone, drives "lonely" state, recovers via talk/play
    stress       -> grows when other needs are critical, gates future
                    proactive nudges (e.g. "take a break"), recovers via play/sleep
    """

    happiness: float = 80.0
    energy: float = 75.0
    hunger: float = 30.0
    social_need: float = 20.0
    stress: float = 10.0

    def as_dict(self) -> dict:
        return {k: round(v) for k, v in asdict(self).items()}


# Per-tick passive decay. One "tick" = TICK_SECONDS of real time (config-driven).
def apply_decay(state: EmotionState, ticks: int) -> EmotionState:
    if ticks <= 0:
        return state

    happiness = state.happiness
    energy = state.energy
    hunger = state.hunger
    social_need = state.social_need
    stress = state.stress

    for _ in range(ticks):
        energy = _clamp(energy - 1)
        hunger = _clamp(hunger + 1)
        happiness = _clamp(happiness - 0.5)
        social_need = _clamp(social_need + 1.5)

        # Stress responds to whether other needs are in a critical zone,
        # rather than drifting on its own — keeps the model debuggable.
        if hunger >= 80 or energy <= 15:
            stress = _clamp(stress + 2)
        else:
            stress = _clamp(stress - 1)

    return EmotionState(
        happiness=happiness,
        energy=energy,
        hunger=hunger,
        social_need=social_need,
        stress=stress,
    )


# Effects of each user action on the emotion state. Kept as plain data so
# balance changes don't require touching control flow.
#
# feed/play/sleep are optional, secondary companion interactions — not a
# game loop, not the product's primary feature (see README "product
# direction" notes). "talk" is not a UI button at all; ConversationOrchestrator
# applies it once per chat turn so conversation itself nudges Lumi's state
# and relationship, matching "relationship grows through conversation."
ACTION_EFFECTS = {
    "feed": {"hunger": -25, "happiness": +5, "stress": -5, "social_need": -5},
    "play": {"happiness": +15, "energy": -15, "hunger": +5, "social_need": -15, "stress": -10},
    "sleep": {"energy": +30, "hunger": +5, "stress": -15},
    "talk": {"happiness": +5, "social_need": -20, "stress": -5},
}

# How long an action's transient mood (e.g. "excited" right after play)
# overrides the computed baseline mood, in seconds.
ACTION_TRANSIENT_MOOD = {
    "feed": ("happy", 20),
    "play": ("excited", 45),
    "sleep": ("sleepy", 60),
    "talk": ("happy", 20),
}

# Reaction/action animation shown client-side while an action plays out —
# distinct from mood (backend-authoritative, drives the character's baseline
# expression) and purely cosmetic: it never influences state, so it's safe
# to keep this mapping simple and not backend-computed.
ACTION_ANIMATION = {
    "feed": "eating",
    "play": "playing",
    "sleep": "sleeping",
    "talk": "talking",
}


def apply_action(state: EmotionState, action: str) -> EmotionState:
    if action not in ACTION_EFFECTS:
        raise ValueError(f"Unknown action: {action}")

    effects = ACTION_EFFECTS[action]
    data = asdict(state)
    for field, delta in effects.items():
        data[field] = _clamp(data[field] + delta)

    return EmotionState(**data)


# Priority-ordered mood rules. First match wins — keep this list short and
# meaningful; every entry must correspond to a distinct visual/behavioral state.
def compute_baseline_mood(state: EmotionState) -> str:
    if state.energy <= 20:
        return "sleepy"
    if state.hunger >= 80:
        return "sad"
    if state.stress >= 75:
        return "stressed"
    if state.happiness <= 25:
        return "sad"
    if state.social_need >= 75:
        return "lonely"
    return "happy"
