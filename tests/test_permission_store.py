from datetime import datetime, timedelta

import pytest

from app.database.db import make_session_factory, init_db
from app.permissions.store import PermissionStore, generate_token
from app.tools.models import RiskLevel


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "test_permission_store.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield PermissionStore(session)
    session_factory.remove()


def test_generate_token_is_long_and_random():
    tokens = {generate_token() for _ in range(100)}
    assert len(tokens) == 100  # no collisions across 100 generations
    assert all(len(t) >= 32 for t in tokens)


def test_create_persists_a_frozen_argument_snapshot(store):
    request = store.create("file.move", {"path": "a.pdf"}, RiskLevel.MEDIUM, summary="Move a.pdf")
    fetched = store.get_by_token(request.token)
    assert fetched.arguments == {"path": "a.pdf"}


def test_get_by_token_unknown_returns_none(store):
    assert store.get_by_token("nonexistent-token") is None


def test_get_by_token_wrong_user_returns_none(store):
    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x", user_id="alice")
    assert store.get_by_token(request.token, user_id="bob") is None
    assert store.get_by_token(request.token, user_id="alice") is not None


def test_expiry_is_set_from_configured_minutes(store):
    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x")
    expected = request.created_at + timedelta(minutes=5)
    assert abs((request.expires_at - expected).total_seconds()) < 2


def test_lazy_expiry_on_read(tmp_path):
    db_path = tmp_path / "test_expiry.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    store = PermissionStore(session, expiry_minutes=-1)  # already expired

    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x")
    fetched = store.get_by_token(request.token)

    assert fetched.status == "expired"
    session_factory.remove()


def test_mark_consumed_succeeds_only_once(store):
    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x")
    assert store.mark_consumed(request.token) is True
    assert store.mark_consumed(request.token) is False  # already consumed


def test_mark_denied_succeeds_only_once(store):
    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x")
    assert store.mark_denied(request.token) is True
    assert store.mark_denied(request.token) is False


def test_mark_consumed_after_denied_fails(store):
    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x")
    store.mark_denied(request.token)
    assert store.mark_consumed(request.token) is False


def test_mark_consumed_on_expired_fails(tmp_path):
    db_path = tmp_path / "test_expiry2.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    store = PermissionStore(session, expiry_minutes=-1)

    request = store.create("file.move", {}, RiskLevel.MEDIUM, summary="x")
    assert store.mark_consumed(request.token) is False
    session_factory.remove()


def test_mark_consumed_unknown_token_returns_false(store):
    assert store.mark_consumed("nonexistent-token") is False
