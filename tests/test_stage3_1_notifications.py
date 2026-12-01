"""Stage 3.1 tests: Centralized Notification Engine, quiet hours, idempotency, retries, and migration."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
import pytest
from sqlalchemy import create_engine, text

from app.models.core import Notification, NotificationPriority, NotificationStatus
from app.services.notification_service import (
    DeliveryResult,
    NotificationChannelAdapter,
    create_notification,
    deliver_notification,
    get_delivery_history,
    is_in_quiet_hours,
    process_due_notifications,
)
from app.services.profile_service import get_or_create_profile


IST = ZoneInfo("Asia/Kolkata")


class FakeAdapter(NotificationChannelAdapter):
    channel_name = "telegram"

    def __init__(self, outcomes: list[DeliveryResult]):
        self.outcomes = list(outcomes)
        self.calls = 0

    def send(self, notification: Notification) -> DeliveryResult:
        self.calls += 1
        if self.outcomes:
            return self.outcomes.pop(0)
        return DeliveryResult(status="SENT")


def test_stage3_1_migration_reversible_and_preserves_data(tmp_path: Path):
    db_path = tmp_path / "stage3_1_mig.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = AlembicConfig("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    # Upgrade to Phase 2 revision and seed existing data
    alembic_command.upgrade(cfg, "d53ed182587c")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO notifications (channel, title, message, is_read, created_at) "
                "VALUES ('dashboard', 'Phase2 Alert', 'Preserved body', 0, CURRENT_TIMESTAMP)"
            )
        )

    # Upgrade to Stage 3.1
    alembic_command.upgrade(cfg, "head")
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT title, status, priority, source_agent FROM notifications WHERE title='Phase2 Alert'")
        ).fetchone()
        assert row is not None
        assert row[0] == "Phase2 Alert"
        assert row[1] == "QUEUED"
        assert row[2] == "medium"
        assert row[3] == "orchestrator"

    # Downgrade back to Phase 2, then re-upgrade to head
    alembic_command.downgrade(cfg, "d53ed182587c")
    alembic_command.upgrade(cfg, "head")
    with engine.connect() as conn:
        row_after = conn.execute(
            text("SELECT title FROM notifications WHERE title='Phase2 Alert'")
        ).fetchone()
        assert row_after is not None
    engine.dispose()


def test_notification_creation_priorities_and_idempotency(client):
    _, SessionLocal = client
    with SessionLocal() as db:
        for prio in ("low", "medium", "high", "urgent"):
            n, created = create_notification(
                db,
                title=f"Test {prio}",
                message="Body",
                priority=prio,
                source_agent="exam_agent",
                idempotency_key=f"key-{prio}",
            )
            assert created is True
            assert n.priority == prio

        # Duplicate idempotency_key returns existing notification without creating a new row
        dup, created_dup = create_notification(
            db,
            title="Duplicate Test",
            message="Should not insert",
            priority="high",
            idempotency_key="key-high",
        )
        assert created_dup is False
        assert dup.title == "Test high"
        assert db.query(Notification).count() == 4

        with pytest.raises(ValueError):
            create_notification(db, title="Bad", message="Bad", priority="critical")


def test_quiet_hours_midnight_crossing_and_deferred_delivery(client):
    _, SessionLocal = client
    with SessionLocal() as db:
        get_or_create_profile(db)

        # Midnight-crossing window: 22:30 -> 06:00 IST
        t_2315_ist = datetime(2026, 12, 1, 23, 15, tzinfo=IST).astimezone(timezone.utc)
        t_0200_ist = datetime(2026, 12, 2, 2, 0, tzinfo=IST).astimezone(timezone.utc)
        t_0605_ist = datetime(2026, 12, 2, 6, 5, tzinfo=IST).astimezone(timezone.utc)

        assert is_in_quiet_hours(t_2315_ist, "22:30", "06:00", "Asia/Kolkata") is True
        assert is_in_quiet_hours(t_0200_ist, "22:30", "06:00", "Asia/Kolkata") is True
        assert is_in_quiet_hours(t_0605_ist, "22:30", "06:00", "Asia/Kolkata") is False

        # Medium priority during quiet hours is deferred, NOT discarded
        n_med, _ = create_notification(
            db,
            title="Study Reminder",
            message="Revise Analog Circuits",
            priority=NotificationPriority.MEDIUM.value,
            channel="dashboard",
        )
        res_med = deliver_notification(db, n_med.id, now_utc=t_2315_ist)
        assert res_med.status == NotificationStatus.SUPPRESSED_QUIET_HOURS.value
        assert res_med.deferred_until is not None

        # Urgent priority bypasses quiet hours immediately
        n_urg, _ = create_notification(
            db,
            title="Urgent Deadline",
            message="TNPSC form closes in 2 hours",
            priority=NotificationPriority.URGENT.value,
            channel="dashboard",
        )
        res_urg = deliver_notification(db, n_urg.id, now_utc=t_2315_ist)
        assert res_urg.status == NotificationStatus.SENT.value

        # After quiet hours end (06:05 IST), deferred notification is delivered
        processed = process_due_notifications(db, now_utc=t_0605_ist)
        assert any(p.id == n_med.id and p.status == NotificationStatus.SENT.value for p in processed)

        history = get_delivery_history(db, n_med.id)
        assert [h.status for h in history] == ["DEFERRED", "SENT"]


def test_retry_exponential_backoff_max_retries_and_recovery(client):
    _, SessionLocal = client
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=IST).astimezone(timezone.utc)

    with SessionLocal() as db:
        get_or_create_profile(db)

        # 1. Transient failure then recovery on attempt 2
        n_rec, _ = create_notification(
            db,
            title="Transient Alert",
            message="Will succeed on retry",
            channel="telegram",
            max_retries=3,
        )
        adapter_rec = FakeAdapter(
            [
                DeliveryResult(status="FAILED", error_message="Temporary timeout"),
                DeliveryResult(status="SENT"),
            ]
        )
        r1 = deliver_notification(
            db, n_rec.id, adapters={"telegram": adapter_rec}, now_utc=t0, base_backoff_seconds=60
        )
        assert r1.status == NotificationStatus.RETRYING.value
        assert r1.retry_count == 1
        assert r1.next_retry_at.replace(tzinfo=timezone.utc) == t0 + timedelta(seconds=60)

        # Before backoff expires -> skipped
        assert process_due_notifications(
            db, adapters={"telegram": adapter_rec}, now_utc=t0 + timedelta(seconds=30)
        ) == []

        # After backoff expires -> recovers to SENT
        recovered = process_due_notifications(
            db, adapters={"telegram": adapter_rec}, now_utc=t0 + timedelta(seconds=65)
        )
        assert len(recovered) == 1
        assert recovered[0].status == NotificationStatus.SENT.value
        assert [h.status for h in get_delivery_history(db, n_rec.id)] == ["RETRYING", "SENT"]

        # 2. Exhausting max_retries transitions to FAILED
        n_fail, _ = create_notification(
            db,
            title="Permanent Fail",
            message="Always fails",
            channel="telegram",
            max_retries=2,
        )
        adapter_fail = FakeAdapter(
            [
                DeliveryResult(status="FAILED", error_message="Err 1"),
                DeliveryResult(status="FAILED", error_message="Err 2"),
            ]
        )
        f1 = deliver_notification(
            db, n_fail.id, adapters={"telegram": adapter_fail}, now_utc=t0, base_backoff_seconds=60
        )
        assert f1.status == NotificationStatus.RETRYING.value
        f2 = deliver_notification(
            db,
            n_fail.id,
            adapters={"telegram": adapter_fail},
            now_utc=t0 + timedelta(seconds=65),
            base_backoff_seconds=60,
        )
        assert f2.status == NotificationStatus.FAILED.value
        assert [h.status for h in get_delivery_history(db, n_fail.id)] == ["RETRYING", "FAILED"]


def test_uncertain_network_outcome_prevents_duplicate_send(client):
    _, SessionLocal = client
    t0 = datetime(2026, 12, 1, 11, 0, tzinfo=IST).astimezone(timezone.utc)

    with SessionLocal() as db:
        get_or_create_profile(db)
        n_unc, _ = create_notification(
            db,
            title="Uncertain Telegram",
            message="Network dropped after POST",
            channel="telegram",
        )
        adapter = FakeAdapter(
            [DeliveryResult(status="UNCERTAIN", error_message="ReadTimeout after request")]
        )
        res = deliver_notification(db, n_unc.id, adapters={"telegram": adapter}, now_utc=t0)
        assert res.status == NotificationStatus.UNCERTAIN.value

        # Subsequent due-notification runs must NOT blindly re-send an UNCERTAIN notification
        again = process_due_notifications(
            db, adapters={"telegram": adapter}, now_utc=t0 + timedelta(minutes=10)
        )
        assert again == []
        assert adapter.calls == 1
        assert [h.status for h in get_delivery_history(db, n_unc.id)] == ["UNCERTAIN"]
