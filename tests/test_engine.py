from datetime import datetime, timedelta

from app.core.engine import LumiEngine


def test_snapshot_has_expected_shape():
    engine = LumiEngine()
    snap = engine.snapshot().as_dict()

    for key in ("happiness", "energy", "hunger", "social_need", "stress",
                "relationship_score", "relationship_stage", "mood", "time", "period"):
        assert key in snap


def test_tick_applies_decay_after_elapsed_time():
    now = datetime(2026, 1, 1, 12, 0, 0)
    engine = LumiEngine(last_update=now, tick_seconds=300)

    before_energy = engine.emotion.energy
    later = now + timedelta(seconds=900)  # 3 ticks
    engine.tick(later)

    assert engine.emotion.energy < before_energy
    assert engine.last_update == later


def test_tick_does_nothing_before_interval_elapses():
    now = datetime(2026, 1, 1, 12, 0, 0)
    engine = LumiEngine(last_update=now, tick_seconds=300)
    before_energy = engine.emotion.energy

    engine.tick(now + timedelta(seconds=10))
    assert engine.emotion.energy == before_energy


def test_apply_action_updates_emotion_and_relationship():
    engine = LumiEngine()
    before_score = engine.relationship.score

    engine.apply_action("talk")

    assert engine.relationship.score > before_score


def test_transient_mood_expires_back_to_baseline():
    now = datetime(2026, 1, 1, 12, 0, 0)
    engine = LumiEngine(last_update=now)

    engine.apply_action("play", now)
    assert engine.current_mood(now) == "excited"

    # well after the transient window
    later = now + timedelta(minutes=5)
    assert engine.current_mood(later) != "excited"


def test_invalid_action_raises():
    engine = LumiEngine()
    try:
        engine.apply_action("nonsense")
        assert False, "expected ValueError"
    except ValueError:
        pass
