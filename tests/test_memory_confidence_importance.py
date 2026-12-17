import pytest

from app.database.db import make_session_factory, init_db
from app.services.memory_service import MemoryService
from app.memory.extraction import RuleBasedExtractor, ManualExtractor
from app.ai.response import validate_extracted_candidates


@pytest.fixture
def service(tmp_path):
    db_path = tmp_path / "test_confidence.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield MemoryService(session)
    session_factory.remove()


def test_explicit_remember_statement_is_high_confidence():
    candidates = RuleBasedExtractor().extract("Remember that I prefer backend development.")
    assert len(candidates) == 1
    assert candidates[0].confidence >= 0.75


def test_llm_extracted_candidate_can_carry_low_confidence():
    """Simulates the AI marking an inference as low-confidence, per the
    updated extraction prompt's guidance (app/ai/prompt.py) — proves the
    validation pipeline preserves that distinction rather than
    normalizing everything to a high default."""
    raw = '[{"memory_type": "preference", "content": "The user may prefer backend development", "importance": 0.4, "confidence": 0.35}]'
    candidates = validate_extracted_candidates(raw)
    assert len(candidates) == 1
    assert candidates[0].confidence < 0.5


def test_inferred_memory_does_not_default_to_high_confidence():
    """If the model omits confidence entirely, the default must NOT be a
    value that implies certainty."""
    raw = '[{"memory_type": "preference", "content": "The user might like backend", "importance": 0.4}]'
    candidates = validate_extracted_candidates(raw)
    assert candidates[0].confidence < 0.8


def test_manual_extractor_is_full_confidence():
    candidates = ManualExtractor().extract("The user's favorite color is blue")
    assert candidates[0].confidence == 1.0


def test_created_memory_preserves_confidence_distinction(service):
    explicit = service.create_memory(
        "The user said to remember: prefer backend development", "preference",
        confidence=0.8, source="rule_extracted", dedupe=False,
    )
    inferred = service.create_memory(
        "The user might prefer backend development", "preference",
        confidence=0.35, source="llm_extracted", dedupe=False,
    )

    assert explicit.confidence > inferred.confidence


def test_trivial_statement_gets_lower_importance_than_career_goal():
    trivial_candidates = RuleBasedExtractor().extract("Today I ate pasta.")
    goal_candidates = RuleBasedExtractor().extract("My goal is to become a backend developer.")

    assert len(trivial_candidates) == 1
    assert len(goal_candidates) == 1
    assert goal_candidates[0].importance > trivial_candidates[0].importance


def test_importance_affects_retrieval_ranking(service):
    low = service.create_memory("The user mentioned: ate pasta today", "episodic", importance=0.2, dedupe=False)
    high = service.create_memory("The user's goal: become a backend developer", "goal", importance=0.9, dedupe=False)

    results = service.retrieve_relevant("tell me something", top_k=2, min_score=0.0, mark_accessed=False)

    assert results[0].id == high.id


def test_not_every_extracted_candidate_gets_equal_importance():
    goal = RuleBasedExtractor().extract("My goal is to learn English.")[0]
    preference = RuleBasedExtractor().extract("I like tea.")[0]
    assert goal.importance != preference.importance
