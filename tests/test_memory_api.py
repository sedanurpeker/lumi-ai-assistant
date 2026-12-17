def test_create_and_list_memory(client):
    resp = client.post("/api/memory", json={"content": "The user likes tea", "memory_type": "preference"})
    assert resp.status_code == 201
    created = resp.get_json()
    assert created["content"] == "The user likes tea"

    resp = client.get("/api/memory")
    assert resp.status_code == 200
    memories = resp.get_json()
    assert len(memories) == 1


def test_create_memory_invalid_type_returns_400(client):
    resp = client.post("/api/memory", json={"content": "x", "memory_type": "nonsense"})
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_create_memory_empty_content_returns_400(client):
    resp = client.post("/api/memory", json={"content": "   ", "memory_type": "semantic"})
    assert resp.status_code == 400


def test_update_memory(client):
    created = client.post("/api/memory", json={"content": "Old", "memory_type": "semantic"}).get_json()

    resp = client.patch(f"/api/memory/{created['id']}", json={"content": "New", "importance": 0.9})
    assert resp.status_code == 200
    updated = resp.get_json()
    assert updated["content"] == "New"
    assert updated["importance"] == 0.9


def test_update_missing_memory_returns_404(client):
    resp = client.patch("/api/memory/9999", json={"content": "New"})
    assert resp.status_code == 404


def test_delete_memory(client):
    created = client.post("/api/memory", json={"content": "Temp", "memory_type": "semantic"}).get_json()

    resp = client.delete(f"/api/memory/{created['id']}")
    assert resp.status_code == 200
    assert resp.get_json()["deleted"] is True

    resp = client.get("/api/memory")
    assert resp.get_json() == []


def test_delete_missing_memory_returns_404(client):
    resp = client.delete("/api/memory/9999")
    assert resp.status_code == 404


def test_clear_all_memories(client):
    client.post("/api/memory", json={"content": "Fact one", "memory_type": "semantic"})
    client.post("/api/memory", json={"content": "Fact two entirely different", "memory_type": "goal"})

    resp = client.delete("/api/memory")
    assert resp.status_code == 200
    assert resp.get_json()["deleted_count"] == 2

    resp = client.get("/api/memory")
    assert resp.get_json() == []


def test_relevant_memories_endpoint(client):
    client.post("/api/memory", json={"content": "The user is building a portfolio website", "memory_type": "semantic"})
    client.post("/api/memory", json={"content": "The user likes tea over coffee", "memory_type": "preference"})

    resp = client.get("/api/memory/relevant?query=how+is+the+portfolio+coming+along")
    assert resp.status_code == 200
    results = resp.get_json()
    assert results[0]["content"].startswith("The user is building a portfolio")


def test_relevant_memories_requires_query(client):
    resp = client.get("/api/memory/relevant")
    assert resp.status_code == 400


def test_post_message_creates_history_only_when_nothing_extractable(client):
    resp = client.post("/api/conversation/message", json={"content": "What time is it?"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["created_memories"] == []
    assert data["message"]  # Lumi still replies via the deterministic fallback provider

    resp = client.get("/api/conversation/recent")
    turns = resp.get_json()
    assert len(turns) == 2  # the user's message AND Lumi's reply are both persisted
    assert turns[0]["role"] == "user"
    assert turns[1]["role"] == "lumi"


def test_post_message_extracts_memory(client):
    resp = client.post(
        "/api/conversation/message",
        json={"content": "Remember that I have a meeting on Monday."},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["created_memories"]) == 1

    resp = client.get("/api/memory")
    memories = resp.get_json()
    assert len(memories) == 1


def test_post_message_requires_content(client):
    resp = client.post("/api/conversation/message", json={"content": "  "})
    assert resp.status_code == 400


def test_new_conversation_starts_fresh_thread(client):
    client.post("/api/conversation/message", json={"content": "first thread message"})
    resp = client.post("/api/conversation/new")
    assert resp.status_code == 200
    assert "conversation_id" in resp.get_json()

    client.post("/api/conversation/message", json={"content": "second thread message"})
    recent = client.get("/api/conversation/recent").get_json()
    # only the new thread's messages come back from get_or_create_active_conversation
    contents = [m["content"] for m in recent]
    assert "second thread message" in contents
    assert "first thread message" not in contents


def test_ai_response_includes_mood_and_relationship_for_ui(client):
    """The chat response must carry enough state for the frontend to update
    the character without a second round-trip."""
    resp = client.post("/api/conversation/message", json={"content": "Hi Lumi!"})
    data = resp.get_json()
    assert data["mood"] in ("happy", "excited", "sleepy", "sad", "stressed", "lonely")
    assert data["relationship_stage"] in ("stranger", "companion", "friend", "close_friend", "best_friend")


def test_ai_response_includes_relationship_score(client):
    """Regression test for the Phase 4 bug: relationship_score must be
    present in the /api/conversation/message response (chat.js reads it
    to render the relationship progress bar)."""
    resp = client.post("/api/conversation/message", json={"content": "Hi Lumi!"})
    data = resp.get_json()
    assert "relationship_score" in data
    assert isinstance(data["relationship_score"], int)


def test_recent_messages_include_timestamps(client):
    client.post("/api/conversation/message", json={"content": "hello"})
    recent = client.get("/api/conversation/recent").get_json()
    assert len(recent) == 2  # user + lumi reply
    assert recent[0]["timestamp"] is not None


# ---------------------------------------------------------------- bilingual + practice mode (Phase 5)

def test_message_accepts_language_parameter(client):
    resp = client.post("/api/conversation/message", json={"content": "Merhaba!", "language": "tr"})
    assert resp.status_code == 200
    assert resp.get_json()["message"]


def test_message_invalid_language_falls_back_to_auto(client):
    resp = client.post("/api/conversation/message", json={"content": "hi", "language": "fr"})
    assert resp.status_code == 200  # doesn't error out, just falls back silently


def test_fallback_provider_responds_in_turkish_when_selected(client):
    resp = client.post("/api/conversation/message", json={"content": "hello", "language": "tr"})
    message = resp.get_json()["message"]
    # deterministic fallback Turkish opener always includes one of these
    assert any(word in message for word in ("Merhaba", "Selam", "Hey"))


def test_fallback_provider_auto_detects_turkish_input(client):
    resp = client.post("/api/conversation/message", json={"content": "Merhaba, bugün nasılsın?", "language": "auto"})
    message = resp.get_json()["message"]
    assert any(word in message for word in ("Merhaba", "Selam", "Hey"))


def test_message_accepts_english_practice_mode_flag(client):
    resp = client.post(
        "/api/conversation/message",
        json={"content": "I goed to work today.", "english_practice_mode": True},
    )
    assert resp.status_code == 200
    assert resp.get_json()["message"]


# ---------------------------------------------------------------- conversation affects relationship

def test_chat_message_increases_relationship(client):
    before = client.get("/api/lumi").get_json()
    resp = client.post("/api/conversation/message", json={"content": "Hi Lumi!"})
    data = resp.get_json()

    assert data["relationship_score"] > before["relationship_score"]
