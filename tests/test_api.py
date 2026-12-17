def test_home_page_loads(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Lumi" in resp.data
    # Phase 4 app shell: nav + all five views should be present in the markup
    assert b'id="view-home"' in resp.data
    assert b'id="view-chat"' in resp.data
    assert b'id="view-memory"' in resp.data
    assert b'id="view-settings"' in resp.data
    assert b'type="module"' in resp.data  # ES module entry point


def test_home_page_serves_all_js_modules(client):
    """Boot-time regression guard: every module app.js imports must
    actually exist and be servable, or the app fails silently in the
    browser console with nothing showing in a Flask test."""
    modules = [
        "app.js", "api.js", "state.js", "ui.js", "character.js",
        "relationship.js", "stats.js", "chat.js", "memory.js",
        "settings.js", "nav.js", "home.js", "preferences.js", "timers.js",
    ]
    for name in modules:
        resp = client.get(f"/static/js/{name}")
        assert resp.status_code == 200, f"{name} did not load"


def test_home_page_serves_stylesheet(client):
    resp = client.get("/static/css/style.css")
    assert resp.status_code == 200


def test_get_lumi_returns_snapshot(client):
    resp = client.get("/api/lumi")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "happiness" in data
    assert "mood" in data
    assert data["mood"] in ("happy", "excited", "sleepy", "sad", "stressed", "lonely")
    assert "relationship_stage" in data
    assert "relationship_score" in data
    assert isinstance(data["relationship_score"], int)


def test_action_requires_post(client):
    resp = client.get("/api/lumi/action/feed")
    assert resp.status_code == 405  # GET no longer allowed for state-mutating actions


def test_valid_action_updates_state(client):
    before = client.get("/api/lumi").get_json()
    resp = client.post("/api/lumi/action/feed")
    assert resp.status_code == 200

    after = resp.get_json()
    assert after["hunger"] <= before["hunger"]
    assert after["relationship_score"] >= before["relationship_score"]


def test_invalid_action_returns_400(client):
    resp = client.post("/api/lumi/action/dance")
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_state_persists_across_requests(client):
    client.post("/api/lumi/action/talk")
    client.post("/api/lumi/action/talk")
    data = client.get("/api/lumi").get_json()
    assert data["relationship_score"] == 6  # 3 points per talk, twice


def test_lumi_reset_restores_defaults(client):
    client.post("/api/lumi/action/feed")
    client.post("/api/lumi/action/feed")
    before = client.get("/api/lumi").get_json()
    assert before["relationship_score"] > 0

    resp = client.post("/api/lumi/reset")
    assert resp.status_code == 200
    after = resp.get_json()
    assert after["relationship_score"] == 0
    assert after["happiness"] == 80
    assert after["hunger"] == 30


def test_lumi_reset_does_not_touch_memories(client):
    client.post("/api/memory", json={"content": "The user likes tea", "memory_type": "preference"})
    client.post("/api/lumi/reset")
    memories = client.get("/api/memory").get_json()
    assert len(memories) == 1  # reset only affects mood/relationship, not memory


def test_system_info_reports_fallback_when_unconfigured(client):
    resp = client.get("/api/system/info")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ai_provider"] == "fallback"
    assert data["ai_active"] is False
    assert "api_key" not in str(data).lower()  # never leak anything secret-shaped


# ---------------------------------------------------------------- optional companion actions

def test_feed_play_sleep_actions_work(client):
    for action in ("feed", "play", "sleep"):
        resp = client.post(f"/api/lumi/action/{action}")
        assert resp.status_code == 200, action


# ---------------------------------------------------------------- reset vs forget everything

def test_reset_lumi_preserves_memories_and_conversations(client):
    client.post("/api/memory", json={"content": "The user likes tea", "memory_type": "preference"})
    client.post("/api/conversation/message", json={"content": "Hello!"})

    client.post("/api/lumi/reset")

    assert len(client.get("/api/memory").get_json()) == 1
    assert len(client.get("/api/conversation/recent").get_json()) == 2  # user + lumi reply


def test_forget_everything_deletes_memories_and_conversations(client):
    client.post("/api/memory", json={"content": "The user likes tea", "memory_type": "preference"})
    client.post("/api/conversation/message", json={"content": "Hello!"})
    client.post("/api/lumi/action/play")  # nudge relationship up so the reset is observable

    resp = client.post("/api/lumi/forget-everything")
    assert resp.status_code == 200
    data = resp.get_json()

    assert data["memories_deleted"] >= 1
    assert data["conversations_deleted"] >= 1
    assert data["relationship_score"] == 0

    assert client.get("/api/memory").get_json() == []
    assert client.get("/api/conversation/recent").get_json() == []


def test_forget_everything_is_distinct_from_reset(client):
    """Regression test for the original product bug: Reset Lumi must NOT
    delete memories/conversations; only Forget Everything does."""
    client.post("/api/memory", json={"content": "test memory", "memory_type": "semantic"})
    client.post("/api/conversation/message", json={"content": "hi"})

    client.post("/api/lumi/reset")
    assert len(client.get("/api/memory").get_json()) == 1
    assert len(client.get("/api/conversation/recent").get_json()) == 2

    client.post("/api/lumi/forget-everything")
    assert client.get("/api/memory").get_json() == []
    assert client.get("/api/conversation/recent").get_json() == []


# ---------------------------------------------------------------- timers (Phase 6)

def test_list_timers_empty_by_default(client):
    resp = client.get("/api/timers")
    assert resp.status_code == 200
    assert resp.get_json() == []


def test_cancel_nonexistent_timer_returns_404(client):
    resp = client.post("/api/timers/9999/cancel")
    assert resp.status_code == 404


def test_no_direct_timer_creation_endpoint_exists(client):
    """Timers can only be created through the AI/tool pipeline, never by
    the frontend calling a creation endpoint directly — there shouldn't be
    a POST /api/timers route at all."""
    resp = client.post("/api/timers", json={"duration_minutes": 25})
    assert resp.status_code in (404, 405)
