from datetime import datetime, timedelta

import pytest

from app.ai.relevance import HybridRelevanceScorer
from app.ai.providers.fake_embedding_provider import FakeEmbeddingProvider
from app.memory.models import MemoryRecord, MemoryType


def make_record(content="test", importance=0.5, access_count=0, updated_at=None, metadata=None, **kwargs):
    return MemoryRecord(
        id=1,
        user_id="local",
        memory_type=MemoryType.SEMANTIC,
        content=content,
        importance=importance,
        access_count=access_count,
        updated_at=updated_at or datetime.now(),
        metadata=metadata or {},
        **kwargs,
    )


def test_semantic_similarity_increases_score():
    provider = FakeEmbeddingProvider()
    scorer = HybridRelevanceScorer(embedding_provider=provider)
    now = datetime.now()

    on_topic = make_record(content="I prefer backend development.", embedding=provider.embed("I prefer backend development."))
    off_topic = make_record(content="I ate pasta today.", embedding=provider.embed("I ate pasta today."))

    query = "Backend tarafına mı odaklanmalıyım?"
    score_on = scorer.score(on_topic, query, now)
    score_off = scorer.score(off_topic, query, now)

    assert score_on > score_off


def test_memory_without_stored_embedding_gets_zero_semantic_contribution():
    provider = FakeEmbeddingProvider()
    scorer = HybridRelevanceScorer(embedding_provider=provider)
    memory = make_record(content="I prefer backend development.", embedding=None)
    assert scorer._semantic_score(memory, "backend") == 0.0


def test_keyword_overlap_increases_score():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    now = datetime.now()

    matching = make_record(content="The user is learning Spanish")
    unrelated = make_record(content="The user likes tea")

    score_match = scorer.score(matching, "how is Spanish going", now)
    score_unrelated = scorer.score(unrelated, "how is Spanish going", now)

    assert score_match > score_unrelated


def test_higher_importance_increases_score_all_else_equal():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    now = datetime.now()

    high = make_record(content="xyz", importance=0.9)
    low = make_record(content="xyz", importance=0.1)

    assert scorer.score(high, "unrelated query", now) > scorer.score(low, "unrelated query", now)


def test_more_recent_memory_scores_higher_all_else_equal():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    now = datetime.now()

    recent = make_record(content="xyz", updated_at=now)
    stale = make_record(content="xyz", updated_at=now - timedelta(days=90))

    assert scorer.score(recent, "unrelated query", now) > scorer.score(stale, "unrelated query", now)


def test_higher_access_count_increases_score_all_else_equal():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    now = datetime.now()

    accessed = make_record(content="xyz", access_count=10)
    never_accessed = make_record(content="xyz", access_count=0)

    assert scorer.score(accessed, "unrelated query", now) > scorer.score(never_accessed, "unrelated query", now)


def test_custom_weights_change_ranking():
    now = datetime.now()
    high_importance_low_keyword = make_record(content="unrelated content here", importance=1.0)
    low_importance_high_keyword = make_record(content="Spanish lessons progress", importance=0.0)

    importance_favoring = HybridRelevanceScorer(
        embedding_provider=None, keyword_weight=0.0, importance_weight=1.0, recency_weight=0.0, access_weight=0.0
    )
    keyword_favoring = HybridRelevanceScorer(
        embedding_provider=None, keyword_weight=1.0, importance_weight=0.0, recency_weight=0.0, access_weight=0.0
    )

    query = "how are my Spanish lessons progressing"

    assert importance_favoring.score(high_importance_low_keyword, query, now) > importance_favoring.score(low_importance_high_keyword, query, now)
    assert keyword_favoring.score(low_importance_high_keyword, query, now) > keyword_favoring.score(high_importance_low_keyword, query, now)


def test_no_embedding_provider_does_not_crash():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    memory = make_record(content="I prefer backend development.")
    score = scorer.score(memory, "backend development", datetime.now())
    assert isinstance(score, float)
    assert score >= 0.0


def test_no_embedding_provider_semantic_weight_is_zero():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    assert scorer.semantic_weight == 0.0


def test_no_embedding_provider_folds_semantic_weight_into_keyword():
    """The semantic weight isn't silently dropped — it's honestly
    redistributed to keyword rather than shrinking every score, and
    critically, it is NOT used to fake a semantic score with keyword data."""
    scorer = HybridRelevanceScorer(embedding_provider=None)
    assert scorer.keyword_weight > HybridRelevanceScorer(embedding_provider=FakeEmbeddingProvider()).keyword_weight


def test_provider_configured_uses_nonzero_semantic_weight():
    scorer = HybridRelevanceScorer(embedding_provider=FakeEmbeddingProvider())
    assert scorer.semantic_weight > 0.0


def test_embedding_provider_failure_does_not_crash_scoring():
    provider = FakeEmbeddingProvider(raise_error=True)
    scorer = HybridRelevanceScorer(embedding_provider=provider)
    memory = make_record(content="anything", embedding=[0.1, 0.2])
    score = scorer.score(memory, "a query", datetime.now())
    assert isinstance(score, float)


def test_superseded_memory_scores_lower_than_equivalent_active_one():
    scorer = HybridRelevanceScorer(embedding_provider=None)
    now = datetime.now()

    active = make_record(content="I prefer backend development", importance=0.5)
    superseded = make_record(content="I prefer backend development", importance=0.5, metadata={"superseded_by_id": 99})

    assert scorer.score(active, "backend development", now) > scorer.score(superseded, "backend development", now)


def test_query_embedding_is_cached_per_scorer_instance():
    provider = FakeEmbeddingProvider()
    scorer = HybridRelevanceScorer(embedding_provider=provider)
    memory1 = make_record(content="a", embedding=[0.1] * 8)
    memory2 = make_record(content="b", embedding=[0.2] * 8)
    now = datetime.now()

    scorer.score(memory1, "same query", now)
    scorer.score(memory2, "same query", now)

    assert provider.embed_calls.count("same query") == 1
