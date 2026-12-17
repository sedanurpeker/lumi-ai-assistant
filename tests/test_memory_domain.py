from datetime import datetime, timedelta

import pytest

from app.memory.models import MemoryRecord, MemoryType, validate_memory_input, InvalidMemoryError
from app.memory.lifecycle import content_similarity, find_duplicate, select_prune_candidates
from app.memory.relevance import KeywordRelevanceScorer, rank_by_relevance, tokenize
from app.memory.extraction import RuleBasedExtractor, ManualExtractor


def make_record(id=1, content="test", importance=0.5, memory_type=MemoryType.SEMANTIC, **kwargs):
    return MemoryRecord(id=id, user_id="local", memory_type=memory_type, content=content, importance=importance, **kwargs)


# ---------------------------------------------------------------- validation

def test_validate_accepts_good_input():
    validate_memory_input("semantic", "the user likes tea", 0.5, 1.0)  # should not raise


def test_validate_rejects_unknown_type():
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("nonsense_type", "content", 0.5, 1.0)


def test_validate_rejects_empty_content():
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("semantic", "   ", 0.5, 1.0)


def test_validate_rejects_out_of_range_importance():
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("semantic", "content", 1.5, 1.0)
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("semantic", "content", -0.1, 1.0)


def test_validate_rejects_out_of_range_confidence():
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("semantic", "content", 0.5, 2.0)


def test_validate_rejects_unknown_source():
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("semantic", "content", 0.5, 1.0, source="telepathy")


def test_validate_rejects_overlong_content():
    with pytest.raises(InvalidMemoryError):
        validate_memory_input("semantic", "x" * 2001, 0.5, 1.0)


# ---------------------------------------------------------------- retention/lifecycle

def test_retention_score_prefers_recent_and_important():
    now = datetime.now()
    fresh_important = make_record(id=1, importance=0.9, updated_at=now)
    stale_unimportant = make_record(id=2, importance=0.1, updated_at=now - timedelta(days=90))

    assert fresh_important.retention_score(now) > stale_unimportant.retention_score(now)


def test_content_similarity_detects_near_duplicates():
    assert content_similarity("the user likes tea", "the user likes tea") == 1.0
    assert content_similarity("the user likes tea", "the user likes coffee") < 0.9
    assert content_similarity("the user likes tea", "The USER likes tea  ") == 1.0


def test_find_duplicate_matches_similar_content():
    existing = [make_record(id=1, content="The user likes tea")]
    dup = find_duplicate("the user likes tea", existing)
    assert dup is not None
    assert dup.id == 1


def test_find_duplicate_returns_none_for_distinct_content():
    existing = [make_record(id=1, content="The user likes tea")]
    dup = find_duplicate("the user is learning Spanish", existing)
    assert dup is None


def test_select_prune_candidates_respects_budget():
    now = datetime.now()
    memories = [
        make_record(id=i, importance=0.1, updated_at=now - timedelta(days=i))
        for i in range(10)
    ]
    pruned = select_prune_candidates(memories, max_count=5, now=now)
    assert len(pruned) == 5
    # the oldest/least important should be the ones pruned
    pruned_ids = {m.id for m in pruned}
    assert 9 in pruned_ids and 8 in pruned_ids


def test_select_prune_candidates_noop_under_budget():
    memories = [make_record(id=i) for i in range(3)]
    assert select_prune_candidates(memories, max_count=10) == []


# ---------------------------------------------------------------- relevance

def test_tokenize_drops_stopwords():
    tokens = tokenize("I am really interested in the portfolio project")
    assert "portfolio" in tokens
    assert "project" in tokens
    assert "the" not in tokens
    assert "i" not in tokens


def test_relevance_scores_topical_overlap_higher():
    scorer = KeywordRelevanceScorer()
    now = datetime.now()

    on_topic = make_record(id=1, content="The user is working on a portfolio website", importance=0.5, updated_at=now)
    off_topic = make_record(id=2, content="The user prefers tea over coffee", importance=0.5, updated_at=now)

    score_on = scorer.score(on_topic, "how is the portfolio project going?", now)
    score_off = scorer.score(off_topic, "how is the portfolio project going?", now)

    assert score_on > score_off


def test_rank_by_relevance_orders_and_limits():
    now = datetime.now()
    memories = [
        make_record(id=1, content="The user likes tea", importance=0.9, updated_at=now),
        make_record(id=2, content="The user is building a portfolio", importance=0.5, updated_at=now),
        make_record(id=3, content="The user finished a marathon", importance=0.5, updated_at=now),
    ]
    scorer = KeywordRelevanceScorer()
    ranked = rank_by_relevance(memories, "tell me about the portfolio", scorer, now, top_k=2)

    assert len(ranked) == 2
    assert ranked[0].id == 2  # topical match should win despite lower importance


# ---------------------------------------------------------------- extraction

def test_rule_based_extractor_detects_remember():
    candidates = RuleBasedExtractor().extract("Remember that I have a dentist appointment on Friday.")
    assert len(candidates) == 1
    assert candidates[0].memory_type == MemoryType.SEMANTIC
    assert "dentist appointment" in candidates[0].content


def test_rule_based_extractor_detects_preference():
    candidates = RuleBasedExtractor().extract("I like working late at night.")
    assert len(candidates) == 1
    assert candidates[0].memory_type == MemoryType.PREFERENCE


def test_rule_based_extractor_detects_goal():
    candidates = RuleBasedExtractor().extract("My goal is to finish my portfolio by June.")
    assert len(candidates) == 1
    assert candidates[0].memory_type == MemoryType.GOAL


def test_rule_based_extractor_ignores_unmatched_text():
    candidates = RuleBasedExtractor().extract("What's the weather like today?")
    assert candidates == []


def test_rule_based_extractor_handles_multiple_sentences():
    text = "I like quiet mornings. My goal is to learn English this year."
    candidates = RuleBasedExtractor().extract(text)
    types = {c.memory_type for c in candidates}
    assert MemoryType.PREFERENCE in types
    assert MemoryType.GOAL in types


def test_manual_extractor_passes_through_content():
    candidates = ManualExtractor().extract("The user's favorite color is blue")
    assert len(candidates) == 1
    assert candidates[0].content == "The user's favorite color is blue"
    assert candidates[0].source == "manual"
