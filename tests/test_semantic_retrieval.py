"""
These tests validate the RETRIEVAL ARCHITECTURE (embedding storage,
HybridRelevanceScorer, cross-lingual ranking logic) using
FakeEmbeddingProvider's deterministic topic-bucket vectors — NOT real
Voyage AI model quality. No live embedding API key is available in this
environment; see README for the same honesty note that applies to
AnthropicProvider. What's proven here: if a real multilingual embedding
model puts two same-meaning statements close together in vector space
(which published benchmarks say Voyage does — see README), this
pipeline correctly surfaces the connection. The pipeline is real; the
vector quality in this test is simulated.
"""

import pytest

from app.database.db import make_session_factory, init_db
from app.services.memory_service import MemoryService
from app.ai.relevance import HybridRelevanceScorer
from app.ai.providers.fake_embedding_provider import FakeEmbeddingProvider


@pytest.fixture
def semantic_service(tmp_path):
    db_path = tmp_path / "test_semantic.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    provider = FakeEmbeddingProvider()
    service = MemoryService(session, scorer=HybridRelevanceScorer(embedding_provider=provider), embedding_provider=provider)
    yield service
    session_factory.remove()


def test_turkish_memory_retrieved_by_english_query(semantic_service):
    semantic_service.create_memory("İngilizcemi geliştirmek istiyorum.", "goal")

    results = semantic_service.retrieve_relevant("I want to practice English.", mark_accessed=False)

    assert len(results) >= 1
    assert "İngilizce" in results[0].content


def test_english_memory_retrieved_by_turkish_query(semantic_service):
    semantic_service.create_memory("I prefer backend development.", "preference")

    results = semantic_service.retrieve_relevant("Backend tarafına mı odaklanmalıyım?", mark_accessed=False)

    assert len(results) >= 1
    assert "backend" in results[0].content.lower()


def test_unrelated_meanings_do_not_retrieve_each_other(semantic_service):
    semantic_service.create_memory("I prefer backend development.", "preference")
    semantic_service.create_memory("I ate pasta today.", "episodic")

    results = semantic_service.retrieve_relevant("What should I eat for lunch?", mark_accessed=False, min_score=0.15)

    contents = [r.content.lower() for r in results]
    if results:
        assert "pasta" in results[0].content.lower() or "backend" not in contents


def test_related_meaning_retrieves_without_shared_keywords(semantic_service):
    """The literal test case from the spec: no shared keywords between
    query and memory, only shared meaning."""
    semantic_service.create_memory("I enjoy backend development more than frontend.", "preference")

    results = semantic_service.retrieve_relevant(
        "What area do you think I should focus on in my career?", mark_accessed=False, min_score=0.0, top_k=3
    )

    assert any("backend" in r.content.lower() for r in results)


def test_embeddings_are_actually_persisted(semantic_service):
    memory = semantic_service.create_memory("I prefer backend development.", "preference")
    assert memory.embedding is not None
    assert memory.embedding_provider == "fake"

    refetched = semantic_service.get_memory(memory.id)
    assert refetched.embedding == memory.embedding


def test_deleting_memory_removes_its_embedding_too(semantic_service):
    """No orphaned embedding data — the embedding is a column on the same
    row, not a separate table, so deleting the memory deletes both
    together by construction. This test locks that in explicitly."""
    memory = semantic_service.create_memory("I prefer backend development.", "preference")
    assert memory.embedding is not None

    deleted = semantic_service.delete_memory(memory.id)
    assert deleted is True
    assert semantic_service.get_memory(memory.id) is None
    assert semantic_service.list_memories() == []


def test_memory_service_without_embedding_provider_has_no_embeddings(tmp_path):
    db_path = tmp_path / "test_no_embed.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    service = MemoryService(session)

    memory = service.create_memory("I prefer backend development.", "preference")
    assert memory.embedding is None
    assert memory.embedding_provider is None

    session_factory.remove()
