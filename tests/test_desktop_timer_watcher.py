import pytest

from app.database.db import make_session_factory, init_db
from app.services.timer_service import TimerService
from desktop.timer_watcher import TimerWatcher


@pytest.fixture
def timer_service(tmp_path):
    db_path = tmp_path / "test_timer_watcher.db"
    engine, session_factory = make_session_factory(f"sqlite:///{db_path}")
    init_db(engine)
    session = session_factory()
    yield TimerService(session)
    session_factory.remove()


def test_poll_once_does_not_notify_when_nothing_completed(timer_service):
    timer_service.create_timer(duration_seconds=600, label="Long timer")  # far in the future
    notified = []
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: notified.append(r))

    watcher.poll_once()
    watcher.poll_once()

    assert notified == []


def test_poll_once_notifies_when_timer_completes(timer_service):
    import time

    # duration_seconds=1, not 0 — a 0-duration timer is already
    # "completed" by the time the FIRST poll runs (there's no
    # active -> dropped transition to observe at all, since it was never
    # seen as active in the first place). A short real sleep between
    # polls is what actually exercises the "was active, now isn't"
    # detection this watcher exists to do.
    record = timer_service.create_timer(duration_seconds=1, label="Short timer")
    notified = []
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: notified.append(r))

    watcher.poll_once()  # sees it as active, remembers its id
    time.sleep(1.2)
    watcher.poll_once()  # now completed and dropped out of the active list -> detected

    assert len(notified) == 1
    assert notified[0].id == record.id
    assert notified[0].label == "Short timer"


def test_completed_timer_only_notified_once(timer_service):
    import time

    timer_service.create_timer(duration_seconds=1, label="Short timer")
    notified = []
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: notified.append(r))

    watcher.poll_once()
    time.sleep(1.2)
    watcher.poll_once()
    watcher.poll_once()
    watcher.poll_once()

    assert len(notified) == 1


def test_cancelled_timer_does_not_trigger_notification(timer_service):
    record = timer_service.create_timer(duration_seconds=600, label="Will be cancelled")
    notified = []
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: notified.append(r))

    watcher.poll_once()  # sees it as active
    timer_service.cancel_timer(record.id)
    watcher.poll_once()  # now dropped out of the active list — but it was cancelled, not completed

    assert notified == []


def test_multiple_completed_timers_all_notified(timer_service):
    import time

    timer_service.create_timer(duration_seconds=1, label="First")
    timer_service.create_timer(duration_seconds=1, label="Second")
    notified = []
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: notified.append(r))

    watcher.poll_once()
    time.sleep(1.2)
    watcher.poll_once()

    labels = {r.label for r in notified}
    assert labels == {"First", "Second"}


def test_notification_callback_failure_does_not_break_polling(timer_service):
    timer_service.create_timer(duration_seconds=0, label="Instant timer")

    def failing_callback(record):
        raise RuntimeError("simulated notification failure")

    watcher = TimerWatcher(timer_service, on_timer_complete=failing_callback)

    watcher.poll_once()
    watcher.poll_once()  # must not raise despite the callback failing


def test_service_query_failure_does_not_break_watcher(timer_service):
    class BrokenTimerService:
        def list_active_timers(self, *a, **kw):
            raise RuntimeError("simulated DB failure")

    watcher = TimerWatcher(BrokenTimerService(), on_timer_complete=lambda r: None)
    watcher.poll_once()  # must not raise


def test_start_and_stop_lifecycle(timer_service):
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: None, poll_interval_seconds=1)
    watcher.start()
    assert watcher._thread is not None
    assert watcher._thread.is_alive()

    watcher.stop()
    assert watcher._thread is None


def test_stop_before_start_is_safe(timer_service):
    watcher = TimerWatcher(timer_service, on_timer_complete=lambda r: None)
    watcher.stop()  # must not raise
