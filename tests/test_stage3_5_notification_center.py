"""Stage 3.5 tests: Dashboard Notification Center APIs, UI, safe retry, and Phase 3 E2E flow."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.models.core import NotificationStatus
from app.scheduler.jobs import run_notification_dispatcher_job, run_official_scan_job
from app.services.notification_service import (
    DeliveryResult,
    NotificationChannelAdapter,
    create_notification,
    deliver_notification,
)
from app.services.reminder_service import create_reminder

IST = ZoneInfo("Asia/Kolkata")


class FailingAdapter(NotificationChannelAdapter):
    channel_name = "dashboard"

    def send(self, notification):
        return DeliveryResult(status="FAILED", error_message="Temporary display error")


def test_notification_center_filters_read_unread_and_safe_retry(client):
    test_client, SessionLocal = client
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=IST).astimezone(timezone.utc)

    with SessionLocal() as db:
        n_sent, _ = create_notification(
            db,
            title="Sent High Alert",
            message="Body 1",
            priority="high",
            source_agent="exam_agent",
            channel="dashboard",
        )
        deliver_notification(db, n_sent.id, now_utc=t0)

        n_fail, _ = create_notification(
            db,
            title="Failed Low Alert",
            message="Body 2",
            priority="low",
            source_agent="secretary_agent",
            channel="dashboard",
            max_retries=1,
        )
        deliver_notification(db, n_fail.id, adapters={"dashboard": FailingAdapter()}, now_utc=t0)

        n_unc, _ = create_notification(
            db,
            title="Uncertain Telegram",
            message="Body 3",
            priority="urgent",
            source_agent="exam_agent",
            channel="telegram",
        )
        # Simulate uncertain outcome
        n_unc.status = NotificationStatus.UNCERTAIN.value
        db.commit()

        sent_id, fail_id, unc_id = n_sent.id, n_fail.id, n_unc.id

    # 1. Filters: all, unread, failed, priority
    assert len(test_client.get("/api/v1/notifications?filter_mode=all").json()) == 3
    assert len(test_client.get("/api/v1/notifications?filter_mode=unread").json()) == 3
    failed_list = test_client.get("/api/v1/notifications?filter_mode=failed").json()
    assert len(failed_list) == 1
    assert failed_list[0]["id"] == fail_id
    assert len(failed_list[0]["deliveries"]) == 1

    urgent_list = test_client.get("/api/v1/notifications?priority=urgent").json()
    assert len(urgent_list) == 1
    assert urgent_list[0]["id"] == unc_id

    # 2. Read / Unread / Mark All Read
    assert test_client.post(f"/api/v1/notifications/{sent_id}/read").json()["is_read"] is True
    assert len(test_client.get("/api/v1/notifications?filter_mode=read").json()) == 1
    assert test_client.post(f"/api/v1/notifications/{sent_id}/unread").json()["is_read"] is False
    assert test_client.post("/api/v1/notifications/read-all").json()["marked_read"] == 3
    assert len(test_client.get("/api/v1/notifications?filter_mode=unread").json()) == 0

    # 3. Safe retry: allowed for FAILED, blocked (409) for SENT and UNCERTAIN
    retried = test_client.post(f"/api/v1/notifications/{fail_id}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == "SENT"
    assert len(retried.json()["deliveries"]) == 2

    assert test_client.post(f"/api/v1/notifications/{sent_id}/retry").status_code == 409
    assert test_client.post(f"/api/v1/notifications/{unc_id}/retry").status_code == 409


def test_phase3_end_to_end_workflow_and_dashboard_ui(client):
    test_client, SessionLocal = client
    now = datetime(2026, 12, 1, 12, 0, tzinfo=IST).astimezone(timezone.utc)

    # 1. Dashboard renders Notification Center elements
    html = test_client.get("/").text
    assert "tab-notifications" in html
    assert "notifFilterMode" in html
    assert "notifPriorityFilter" in html
    assert "navUnreadBadge" in html

    # 2. Reminder -> Scheduled Dispatcher -> Notification Center
    with SessionLocal() as db:
        create_reminder(
            db,
            title="E2E Study Check",
            remind_at=now - timedelta(minutes=1),
            recurrence="none",
            priority="high",
            channel="dashboard",
        )
    assert run_notification_dispatcher_job(session_factory=SessionLocal, now_utc=now) is True

    # 3. Official Monitor -> New Notice -> Notification Center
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
            return FakeResp(200, b"<html><body>New Official Recruitment 2027</body></html>")

    assert run_official_scan_job(session_factory=SessionLocal, now_utc=now, http_session=FakeSession()) is True

    # Verify both reminder and official monitor notifications appear in Notification Center API
    all_notifs = test_client.get("/api/v1/notifications").json()
    titles = [n["title"] for n in all_notifs]
    assert any("E2E Study Check" in t for t in titles)
    assert any("Page Update Detected" in t for t in titles)
