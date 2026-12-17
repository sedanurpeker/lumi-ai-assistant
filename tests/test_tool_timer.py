import pytest

from app.database.db import make_session_factory, init_db
from app.services.timer_service import TimerService
from app.tools.timer import TimerTool, MIN_DURATION_MINUTES, MAX_DURATION_MINUTES
from app.tools.models import ToolValidationError


@pytest.fixture
def timer_service(tmp_path):
    db_path = tmp_path / "test_timer.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield TimerService(session)
    session_factory.remove()


@pytest.fixture
def tool(timer_service):
    return TimerTool(timer_service)


# ---------------------------------------------------------------- validation

def test_valid_duration(tool):
    args = tool.validate_arguments({"duration_minutes": 25})
    assert args["duration_minutes"] == 25


def test_invalid_duration_zero_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"duration_minutes": 0})


def test_invalid_duration_negative_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"duration_minutes": -5})


def test_maximum_duration_enforced(tool):
    tool.validate_arguments({"duration_minutes": MAX_DURATION_MINUTES})  # boundary OK
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"duration_minutes": MAX_DURATION_MINUTES + 1})


def test_minimum_duration_boundary(tool):
    tool.validate_arguments({"duration_minutes": MIN_DURATION_MINUTES})  # should not raise


def test_missing_duration_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({})


def test_wrong_type_duration_rejected(tool):
    with pytest.raises(ToolValidationError):
        tool.validate_arguments({"duration_minutes": "twenty five"})


# ---------------------------------------------------------------- execution / state

def test_timer_creation_returns_structured_result(tool):
    args = tool.validate_arguments({"duration_minutes": 25, "label": "Focus session"})
    result = tool.execute(args)

    assert result.success is True
    assert result.data["duration_minutes"] == 25
    assert result.data["label"] == "Focus session"
    assert result.data["status"] == "running"
    assert "timer_id" in result.data
    assert "completes_at" in result.data


def test_timer_creation_without_label(tool):
    args = tool.validate_arguments({"duration_minutes": 10})
    result = tool.execute(args)
    assert result.success is True
    assert result.data["label"] is None


def test_timer_appears_in_active_list(tool, timer_service):
    args = tool.validate_arguments({"duration_minutes": 15})
    tool.execute(args)

    active = timer_service.list_active_timers()
    assert len(active) == 1
    assert active[0].duration_seconds == 15 * 60
    assert active[0].status == "running"


def test_timer_cancel(tool, timer_service):
    args = tool.validate_arguments({"duration_minutes": 15})
    result = tool.execute(args)
    timer_id = result.data["timer_id"]

    cancelled = timer_service.cancel_timer(timer_id)
    assert cancelled is True
    assert timer_service.list_active_timers() == []


def test_cancel_nonexistent_timer_returns_false(timer_service):
    assert timer_service.cancel_timer(9999) is False


def test_get_timer_returns_record_for_existing_timer(tool):
    args = tool.validate_arguments({"duration_minutes": 15})
    result = tool.execute(args)
    timer_id = result.data["timer_id"]

    record = tool.timer_service.get_timer(timer_id)
    assert record is not None
    assert record.id == timer_id


def test_get_timer_returns_none_for_missing_timer(timer_service):
    assert timer_service.get_timer(9999) is None


def test_get_timer_isolated_per_user(timer_service):
    record = timer_service.create_timer(duration_seconds=600, user_id="alice")
    assert timer_service.get_timer(record.id, user_id="bob") is None
    assert timer_service.get_timer(record.id, user_id="alice") is not None


def test_get_timer_lazily_marks_completed(timer_service):
    import time

    record = timer_service.create_timer(duration_seconds=1)
    time.sleep(1.2)

    fetched = timer_service.get_timer(record.id)
    assert fetched.status == "completed"
