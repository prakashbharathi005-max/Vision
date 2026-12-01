"""Stage 3.4 tests: Standalone APScheduler, briefing jobs, and TelegramChannelAdapter."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from app.config import get_settings
from app.models.core import (
    Approval,
    ApprovalStatus,
    Notification,
    NotificationDelivery,
    NotificationStatus,
    OfficialNotice,
    ReminderStatus,
    Task,
    TaskPriority,
)
from app.scheduler.jobs import (
    _execute_with_session,
    build_morning_briefing,
    run_morning_briefing_job,
    run_notification_dispatcher_job,
    run_official_scan_job,
)
from app.scheduler.runner import (
    SchedulerAlreadyRunningError,
    build_scheduler,
    start_scheduler,
    stop_scheduler,
)
from app.services.notification_service import (
    TelegramChannelAdapter,
    create_notification,
    deliver_notification,
    get_delivery_history,
)
from app.services.reminder_service import create_reminder

IST = ZoneInfo("Asia/Kolkata")


class MockTelegramHTTP:
    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def post(self, url, json=None, timeout=10):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class MockHTTPResp:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body or {"ok": True}

    def json(self):
        return self._body


def test_scheduler_startup_shutdown_single_instance_and_jobs(client, tmp_path: Path):
    _, SessionLocal = client
    lock_file = tmp_path / "test_sched.lock"

    scheduler, lock = start_scheduler(session_factory=SessionLocal, lock_path=lock_file)
    try:
        assert scheduler.running is True
        assert str(scheduler.timezone) == "Asia/Kolkata"
        job_ids = {j.id for j in scheduler.get_jobs()}
        assert job_ids == {
            "notification_dispatcher",
            "morning_briefing",
            "official_exam_scan",
            "job_discovery_scan",
            "daily_review",
            "weekly_review",
        }

        # Duplicate scheduler instance must be blocked by single-instance lock
        with pytest.raises(SchedulerAlreadyRunningError):
            start_scheduler(session_factory=SessionLocal, lock_path=lock_file)

        # Re-building with same job IDs never duplicates jobs
        b2 = build_scheduler(session_factory=SessionLocal)
        assert len(b2.get_jobs()) == 6
    finally:
        stop_scheduler(scheduler, lock)

    assert scheduler.running is False


def test_telegram_adapter_security_timeouts_rate_limits_and_missing_creds(client, monkeypatch):
    _, SessionLocal = client
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=IST).astimezone(timezone.utc)

    with SessionLocal() as db:
        # 1. Missing credentials -> safely disabled, no token leaked
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
        monkeypatch.delenv("TELEGRAM_ALLOWED_USER_ID", raising=False)
        get_settings.cache_clear()

        n1, _ = create_notification(db, title="NoCreds", message="Test", channel="telegram")
        r1 = deliver_notification(db, n1.id, now_utc=t0)
        assert r1.status == NotificationStatus.RETRYING.value
        hist1 = get_delivery_history(db, n1.id)
        assert "disabled" in hist1[0].error_message.lower()

        # 2. Configure credentials via monkeypatch
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE_TOKEN_SECRET")
        monkeypatch.setenv("TELEGRAM_ALLOWED_USER_ID", "99887766")
        get_settings.cache_clear()

        # Unauthorized recipient rejected
        bad_adapter = TelegramChannelAdapter(
            http_client=MockTelegramHTTP(MockHTTPResp(200, {"ok": True})),
            target_chat_id=11111111,
        )
        n2, _ = create_notification(db, title="Unauth", message="Blocked", channel="telegram")
        r2 = deliver_notification(db, n2.id, adapters={"telegram": bad_adapter}, now_utc=t0)
        assert r2.status == NotificationStatus.RETRYING.value
        assert "Unauthorized" in get_delivery_history(db, n2.id)[0].error_message
        assert "FAKE_TOKEN_SECRET" not in get_delivery_history(db, n2.id)[0].error_message

        # Valid 200 OK -> SENT
        ok_http = MockTelegramHTTP(MockHTTPResp(200, {"ok": True}))
        ok_adapter = TelegramChannelAdapter(http_client=ok_http)
        n3, _ = create_notification(db, title="Valid", message="Hello", channel="telegram")
        r3 = deliver_notification(db, n3.id, adapters={"telegram": ok_adapter}, now_utc=t0)
        assert r3.status == NotificationStatus.SENT.value
        assert ok_http.calls[0]["json"]["chat_id"] == 99887766

        # HTTP 429 rate limit -> RETRYING
        rate_adapter = TelegramChannelAdapter(http_client=MockTelegramHTTP(MockHTTPResp(429, {})))
        n4, _ = create_notification(db, title="RateLimit", message="Wait", channel="telegram")
        r4 = deliver_notification(db, n4.id, adapters={"telegram": rate_adapter}, now_utc=t0)
        assert r4.status == NotificationStatus.RETRYING.value
        assert "429" in get_delivery_history(db, n4.id)[0].error_message

        # ReadTimeout -> UNCERTAIN (prevents duplicate resend)
        timeout_adapter = TelegramChannelAdapter(
            http_client=MockTelegramHTTP(requests.ReadTimeout("timeout"))
        )
        n5, _ = create_notification(db, title="Timeout", message="Uncertain", channel="telegram")
        r5 = deliver_notification(db, n5.id, adapters={"telegram": timeout_adapter}, now_utc=t0)
        assert r5.status == NotificationStatus.UNCERTAIN.value
        assert [h.status for h in get_delivery_history(db, n5.id)] == ["UNCERTAIN"]

    get_settings.cache_clear()


def test_scheduler_jobs_briefing_dispatcher_monitor_and_restart_safety(client):
    _, SessionLocal = client
    now = datetime(2026, 12, 1, 6, 30, tzinfo=IST).astimezone(timezone.utc)

    with SessionLocal() as db:
        # Seed due recurring reminder, high-priority task, pending approval, and official notice
        create_reminder(
            db,
            title="Daily Revision",
            remind_at=now - timedelta(minutes=2),
            recurrence="daily",
            channel="dashboard",
        )
        db.add(Task(title="Verify TNPSC Cutoff", priority=TaskPriority.HIGH.value))
        db.add(
            Approval(
                action_type="submit_job_application",
                target="ChipCorp",
                summary="Submit VLSI application",
                status=ApprovalStatus.PENDING_APPROVAL.value,
                expires_at=now + timedelta(hours=12),
            )
        )
        db.commit()

        # Briefing text reflects actual DB records
        briefing = build_morning_briefing(db, now_utc=now)
        assert "Daily Revision" in briefing
        assert "Verify TNPSC Cutoff" in briefing
        assert "Submit VLSI application" in briefing

    # 1. Dispatcher job processes due reminder & delivers notification
    assert run_notification_dispatcher_job(session_factory=SessionLocal, now_utc=now) is True
    with SessionLocal() as db:
        assert db.query(Notification).count() == 1
        assert db.query(NotificationDelivery).count() == 1

    # 2. Morning briefing job is idempotent across restarts on the same IST date
    assert run_morning_briefing_job(session_factory=SessionLocal, now_utc=now) is True
    assert run_morning_briefing_job(session_factory=SessionLocal, now_utc=now) is True
    with SessionLocal() as db:
        briefings = db.query(Notification).filter(Notification.title.like("VISION Morning Briefing%")).all()
        assert len(briefings) == 1

    # 3. Official monitor job integration (mocked HTTP)
    class FakeResp:
        def __init__(self, code, data):
            self.status_code = code
            self.content = data
            self.text = data.decode("utf-8", errors="replace")
            self.headers = {"Content-Type": "text/html"}

    class FakeSession:
        def get(self, url, **_kwargs):
            if url.endswith("/robots.txt"):
                return FakeResp(404, b"")
            return FakeResp(200, b"<html><body>Official Notice Update</body></html>")

    assert run_official_scan_job(session_factory=SessionLocal, now_utc=now, http_session=FakeSession()) is True
    with SessionLocal() as db:
        assert db.query(OfficialNotice).count() == 6

    # 4. Job exception isolation does not crash caller
    def _boom(_db):
        raise RuntimeError("Simulated DB error")

    assert _execute_with_session("failing_job", SessionLocal, _boom) is False
