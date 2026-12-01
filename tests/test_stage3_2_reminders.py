"""Stage 3.2 tests: Reminder Management, NL parsing (EN/TA/Tanglish), recurrence, and notifications."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, text

from app.models.core import Notification, NotificationDelivery, Reminder, ReminderStatus
from app.services.reminder_service import (
    compute_next_occurrence,
    parse_natural_reminder,
    process_due_reminders,
)

IST = ZoneInfo("Asia/Kolkata")


def test_stage3_2_migration_reversible_and_preserves_data(tmp_path: Path):
    db_path = tmp_path / "stage3_2_mig.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = AlembicConfig("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    alembic_command.upgrade(cfg, "95f6d52546df")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO reminders (title, message, remind_at, recurrence, is_sent, created_at) "
                "VALUES ('Old Reminder', 'Keep me', CURRENT_TIMESTAMP, 'daily', 0, CURRENT_TIMESTAMP)"
            )
        )

    alembic_command.upgrade(cfg, "head")
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT title, status, priority FROM reminders WHERE title='Old Reminder'")
        ).fetchone()
        assert row is not None
        assert row[0] == "Old Reminder"
        assert row[1] == "ACTIVE"
        assert row[2] == "medium"

    alembic_command.downgrade(cfg, "95f6d52546df")
    alembic_command.upgrade(cfg, "head")
    with engine.connect() as conn:
        row_after = conn.execute(
            text("SELECT title FROM reminders WHERE title='Old Reminder'")
        ).fetchone()
        assert row_after is not None
    engine.dispose()


def test_recurrence_next_occurrence_calculations():
    # Daily in IST
    d_base = datetime(2026, 12, 1, 7, 0, tzinfo=IST).astimezone(timezone.utc)
    d_next = compute_next_occurrence(d_base, "daily").astimezone(IST)
    assert (d_next.year, d_next.month, d_next.day, d_next.hour) == (2026, 12, 2, 7)

    # Weekly in IST
    w_next = compute_next_occurrence(d_base, "weekly").astimezone(IST)
    assert (w_next.year, w_next.month, w_next.day, w_next.hour) == (2026, 12, 8, 7)

    # Weekdays: Friday 2026-12-04 -> Monday 2026-12-07
    fri = datetime(2026, 12, 4, 9, 0, tzinfo=IST).astimezone(timezone.utc)
    mon = compute_next_occurrence(fri, "weekdays").astimezone(IST)
    assert mon.weekday() == 0
    assert (mon.year, mon.month, mon.day, mon.hour) == (2026, 12, 7, 9)

    # Monthly clamping: Jan 31 -> Feb 28 (non-leap 2027)
    jan31 = datetime(2027, 1, 31, 8, 30, tzinfo=IST).astimezone(timezone.utc)
    feb28 = compute_next_occurrence(jan31, "monthly").astimezone(IST)
    assert (feb28.year, feb28.month, feb28.day, feb28.hour, feb28.minute) == (2027, 2, 28, 8, 30)

    # Custom interval
    c_next = compute_next_occurrence(d_base, "custom", "every_n_days:3").astimezone(IST)
    assert (c_next.year, c_next.month, c_next.day) == (2026, 12, 4)


def test_natural_language_parsing_en_ta_tanglish():
    ref_utc = datetime(2026, 12, 1, 9, 0, tzinfo=IST).astimezone(timezone.utc)

    # English tomorrow 7 AM
    p1 = parse_natural_reminder("Remind me tomorrow at 7 AM.", now_utc=ref_utc)
    assert p1.needs_clarification is False
    t1 = p1.remind_at_utc.astimezone(IST)
    assert (t1.year, t1.month, t1.day, t1.hour, t1.minute) == (2026, 12, 2, 7, 0)

    # Tanglish tomorrow morning 6 manikku
    p2 = parse_natural_reminder("Naalaikku morning 6 manikku remind pannu.", now_utc=ref_utc)
    assert p2.needs_clarification is False
    t2 = p2.remind_at_utc.astimezone(IST)
    assert (t2.year, t2.month, t2.day, t2.hour, t2.minute) == (2026, 12, 2, 6, 0)

    # Tamil
    p3 = parse_natural_reminder("நாளை காலை 6 மணிக்கு படிக்க remind பண்ணு", now_utc=ref_utc)
    assert p3.needs_clarification is False
    t3 = p3.remind_at_utc.astimezone(IST)
    assert (t3.year, t3.month, t3.day, t3.hour, t3.minute) == (2026, 12, 2, 6, 0)

    # Relative offset: after 30 minutes
    p4 = parse_natural_reminder("Remind me after 30 minutes.", now_utc=ref_utc)
    assert p4.needs_clarification is False
    assert p4.remind_at_utc == ref_utc + timedelta(minutes=30)

    # Tomorrow evening 8 PM + title
    p5 = parse_natural_reminder("Tomorrow evening 8 PM remind me to apply for jobs.", now_utc=ref_utc)
    assert p5.needs_clarification is False
    t5 = p5.remind_at_utc.astimezone(IST)
    assert (t5.year, t5.month, t5.day, t5.hour) == (2026, 12, 2, 20)
    assert "apply for jobs" in p5.title.lower()

    # Weekly Monday with explicit time
    p6 = parse_natural_reminder("Every Monday 8 AM remind me to study.", now_utc=ref_utc)
    assert p6.needs_clarification is False
    assert p6.recurrence == "weekly"
    assert p6.remind_at_utc.astimezone(IST).weekday() == 0


def test_ambiguous_reminder_clarification_across_channels(client):
    test_client, _ = client

    # Ambiguous: "Every Monday remind me to study." (missing clock time)
    r1 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "Every Monday remind me to study.", "channel": "dashboard"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["requires_clarification"] is True
    assert d1["clarification_id"] is not None

    # Answer from Telegram with exact time
    r2 = test_client.post(
        "/api/v1/assistant/chat",
        json={"message": "7 AM", "channel": "telegram"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["requires_clarification"] is False
    assert "Scheduled reminder" in d2["reply"]

    reminders = test_client.get("/api/v1/reminders").json()
    assert len(reminders) == 1
    assert reminders[0]["recurrence"] == "weekly"


def test_reminder_lifecycle_views_duplicate_prevention_and_notification_engine(client):
    test_client, SessionLocal = client

    # Naive IST timestamp normalized cleanly + duplicate prevention
    ist_future = "2027-05-01T09:00:00"
    r1 = test_client.post(
        "/api/v1/reminders",
        json={"title": "GATE Mock Test", "remind_at": ist_future, "recurrence": "daily", "priority": "high"},
    )
    assert r1.status_code == 201
    rem_id = r1.json()["id"]

    # Duplicate POST with same title/time/recurrence returns existing ID
    r_dup = test_client.post(
        "/api/v1/reminders",
        json={"title": "GATE Mock Test", "remind_at": ist_future, "recurrence": "daily", "priority": "high"},
    )
    assert r_dup.status_code == 201
    assert r_dup.json()["id"] == rem_id
    assert len(test_client.get("/api/v1/reminders").json()) == 1

    # Snooze +15m
    snz = test_client.post(f"/api/v1/reminders/{rem_id}/snooze", json={"minutes": 15})
    assert snz.status_code == 200
    assert snz.json()["status"] == ReminderStatus.SNOOZED.value

    # Reschedule to a past due time so we can test overdue & notification engine
    past_ist = (datetime.now(IST) - timedelta(minutes=10)).replace(tzinfo=None).isoformat()
    resched = test_client.post(
        f"/api/v1/reminders/{rem_id}/reschedule",
        json={"remind_at": past_ist, "recurrence": "daily"},
    )
    assert resched.status_code == 200
    assert resched.json()["status"] == ReminderStatus.ACTIVE.value

    overdue = test_client.get("/api/v1/reminders?view=overdue").json()
    assert len(overdue) == 1

    # Process due reminders via centralized notification engine
    with SessionLocal() as db:
        processed = process_due_reminders(db)
        assert len(processed) == 1
        # Recurring reminder stays ACTIVE and advances to next day
        assert processed[0].status == ReminderStatus.ACTIVE.value
        assert processed[0].is_sent is False
        assert db.query(Notification).count() == 1
        assert db.query(NotificationDelivery).count() == 1

    # Complete and verify completed view
    comp = test_client.post(f"/api/v1/reminders/{rem_id}/complete")
    assert comp.status_code == 200
    assert comp.json()["status"] == ReminderStatus.COMPLETED.value
    assert len(test_client.get("/api/v1/reminders?view=completed").json()) == 1

    # Create a second reminder and dismiss it
    r2 = test_client.post(
        "/api/v1/reminders",
        json={"title": "Optional Webinar", "remind_at": "2027-06-01T18:00:00", "recurrence": "none"},
    )
    rem_2_id = r2.json()["id"]
    dis = test_client.post(f"/api/v1/reminders/{rem_2_id}/dismiss")
    assert dis.status_code == 200
    assert dis.json()["status"] == ReminderStatus.DISMISSED.value
    assert len(test_client.get("/api/v1/reminders?view=dismissed").json()) == 1
