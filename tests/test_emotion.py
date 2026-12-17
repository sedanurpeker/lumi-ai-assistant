from app.emotion.emotion_system import (
    EmotionState,
    apply_decay,
    apply_action,
    compute_baseline_mood,
)


def test_decay_moves_stats_in_expected_direction():
    state = EmotionState(happiness=80, energy=75, hunger=30, social_need=20, stress=10)
    decayed = apply_decay(state, ticks=5)

    assert decayed.energy < state.energy
    assert decayed.hunger > state.hunger
    assert decayed.happiness < state.happiness
    assert decayed.social_need > state.social_need


def test_decay_zero_ticks_is_noop():
    state = EmotionState()
    assert apply_decay(state, 0) == state


def test_decay_clamps_within_bounds():
    state = EmotionState(happiness=0, energy=0, hunger=100, social_need=100, stress=100)
    decayed = apply_decay(state, ticks=1000)

    assert 0 <= decayed.happiness <= 100
    assert 0 <= decayed.energy <= 100
    assert 0 <= decayed.hunger <= 100
    assert 0 <= decayed.social_need <= 100
    assert 0 <= decayed.stress <= 100


def test_feed_reduces_hunger_and_raises_happiness():
    state = EmotionState(hunger=50, happiness=50)
    fed = apply_action(state, "feed")

    assert fed.hunger < state.hunger
    assert fed.happiness > state.happiness


def test_unknown_action_raises():
    state = EmotionState()
    try:
        apply_action(state, "dance")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_mood_priority_sleepy_beats_everything():
    state = EmotionState(energy=5, hunger=90, happiness=5, social_need=90, stress=90)
    assert compute_baseline_mood(state) == "sleepy"


def test_mood_defaults_to_happy():
    state = EmotionState(happiness=80, energy=80, hunger=10, social_need=10, stress=5)
    assert compute_baseline_mood(state) == "happy"


def test_mood_lonely_when_social_need_high_but_otherwise_fine():
    state = EmotionState(happiness=80, energy=80, hunger=10, social_need=80, stress=5)
    assert compute_baseline_mood(state) == "lonely"

