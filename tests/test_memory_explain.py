import pytest

from app.database.db import make_session_factory, init_db
from app.services.memory_service import MemoryService


@pytest.fixture
def service(tmp_path):
    db_path = tmp_path / "test_explain.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield MemoryService(session)
    session_factory.remove()


def test_explain_manual_memory(service):
    memory = service.create_memory("The user likes tea", "preference", source="manual")
    explanation = service.explain_memory(memory.id)
    assert explanation is not None
    assert len(explanation) > 0


def test_explain_rule_extracted_memory_mentions_conversation(service):
    memory = service.create_memory("The user said to remember: dentist appointment", "semantic", source="rule_extracted")
    explanation = service.explain_memory(memory.id)
    assert "conversation" in explanation.lower() or "told" in explanation.lower()


def test_explain_llm_extracted_low_confidence_notes_uncertainty(service):
    memory = service.create_memory(
        "The user might prefer backend", "preference", source="llm_extracted", confidence=0.3
    )
    explanation = service.explain_memory(memory.id)
    assert "certain" in explanation.lower() or "not fully" in explanation.lower()


def test_explain_nonexistent_memory_returns_none(service):
    assert service.explain_memory(9999) is None


def test_explanation_never_exposes_embedding_or_database_internals(service):
    memory = service.create_memory("The user likes tea", "preference")
    explanation = service.explain_memory(memory.id)
    assert "embedding" not in explanation.lower()
    assert "vector" not in explanation.lower()
    assert "database" not in explanation.lower()
    # Checks for an actual ID-shaped reference ("id: 1", "memory #1"), not
    # just any occurrence of the digit — which would trivially collide
    # with dates like "August 18".
    assert "id:" not in explanation.lower()
    assert f"#{memory.id}" not in explanation
    assert "memory id" not in explanation.lower()


def test_explanation_isolated_per_user(service):
    memory = service.create_memory("Alice's memory", "semantic", user_id="alice")
    assert service.explain_memory(memory.id, user_id="bob") is None
    assert service.explain_memory(memory.id, user_id="alice") is not None


def test_explain_endpoint_returns_friendly_text(client):
    created = client.post("/api/memory", json={"content": "The user likes tea", "memory_type": "preference"}).get_json()
    resp = client.get(f"/api/memory/{created['id']}/explain")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "explanation" in data
    assert len(data["explanation"]) > 0


def test_explain_endpoint_404_for_missing_memory(client):
    resp = client.get("/api/memory/9999/explain")
    assert resp.status_code == 404


def test_explain_endpoint_never_exposes_vector_data(client):
    created = client.post("/api/memory", json={"content": "The user likes tea", "memory_type": "preference"}).get_json()
    resp = client.get(f"/api/memory/{created['id']}/explain")
    body_text = str(resp.get_json())
    assert "embedding" not in body_text.lower()
    assert "dimension" not in body_text.lower()
