from app.relationship.relationship import Relationship, stage_for_score


def test_starts_as_stranger():
    r = Relationship()
    assert r.stage == "stranger"


def test_stage_thresholds():
    assert stage_for_score(0) == "stranger"
    assert stage_for_score(10) == "companion"
    assert stage_for_score(25) == "friend"
    assert stage_for_score(50) == "close_friend"
    assert stage_for_score(100) == "best_friend"


def test_interactions_only_increase_score():
    r = Relationship(score=5)
    r2 = r.register_interaction("talk")
    assert r2.score > r.score


def test_unknown_action_gives_zero_points_never_decreases():
    r = Relationship(score=5)
    r2 = r.register_interaction("unknown_action")
    assert r2.score == r.score  # never goes down, not even for an invalid action


def test_relationship_is_immutable_per_call():
    r = Relationship(score=5)
    r.register_interaction("talk")
    assert r.score == 5  # original untouched; register_interaction returns a new instance
