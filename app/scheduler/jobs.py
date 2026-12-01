"""Scheduled job implementations for VISION (Stage 3.4)."""

from datetime import datetime, timedelta, timezone
import logging
import time as time_mod
from typing import Callable, Dict, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.models.core import (
    Approval,
    ApprovalStatus,
    NotificationPriority,
    OfficialNotice,
    Reminder,
    ReminderStatus,
    Task,
    TaskPriority,
    TaskStatus,
)
from app.services.job_discovery_service import run_job_discovery_scan
from app.services.notification_service import (
    NotificationChannelAdapter,
    create_notification,
    deliver_notification,
    process_due_notifications,
)
from app.services.official_monitor_service import check_source, seed_official_sources
from app.services.reminder_service import list_reminders, process_due_reminders

logger = logging.getLogger("vision.scheduler")
IST = ZoneInfo("Asia/Kolkata")


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _active_delivery_channels() -> list[str]:
    settings = get_settings()
    if settings.is_telegram_configured:
        return ["dashboard", "telegram"]
    return ["dashboard"]


def build_morning_briefing(db: Session, now_utc: Optional[datetime] = None) -> str:
    """Build a factual morning briefing from actual database records only."""
    now = _as_utc(now_utc or datetime.now(timezone.utc))
    now_ist = now.astimezone(IST)
    today_date = now_ist.date()

    all_active = list_reminders(db, view="upcoming", now_utc=now)
    todays_reminders = [
        r for r in all_active if _as_utc(r.snoozed_until or r.remind_at).astimezone(IST).date() == today_date
    ]
    overdue_reminders = list_reminders(db, view="overdue", now_utc=now)

    notices = (
        db.query(OfficialNotice)
        .order_by(OfficialNotice.detected_at.desc(), OfficialNotice.id.desc())
        .limit(5)
        .all()
    )
    deadlines = [n for n in notices if n.application_end and n.application_end.lower() != "unknown"]

    pending_approvals = (
        db.query(Approval)
        .filter(Approval.status == ApprovalStatus.PENDING_APPROVAL.value)
        .order_by(Approval.created_at.desc())
        .limit(5)
        .all()
    )

    important_tasks = (
        db.query(Task)
        .filter(
            Task.status.in_([TaskStatus.PENDING.value, TaskStatus.IN_PROGRESS.value]),
            Task.priority.in_([TaskPriority.HIGH.value, TaskPriority.URGENT.value]),
        )
        .order_by(Task.created_at.desc())
        .limit(5)
        .all()
    )

    lines = [f"VISION Morning Briefing ({now_ist.strftime('%Y-%m-%d %H:%M IST')})"]

    lines.append("\n1. Today's Reminders:")
    if todays_reminders:
        for r in todays_reminders[:5]:
            t_str = _as_utc(r.snoozed_until or r.remind_at).astimezone(IST).strftime("%H:%M IST")
            lines.append(f"- {r.title} ({t_str})")
    else:
        lines.append("- None scheduled for today.")

    lines.append("\n2. Overdue Reminders:")
    if overdue_reminders:
        for r in overdue_reminders[:5]:
            lines.append(f"- {r.title} (was due {_as_utc(r.remind_at).astimezone(IST).strftime('%Y-%m-%d %H:%M IST')})")
    else:
        lines.append("- None.")

    lines.append("\n3. Upcoming Exam Deadlines:")
    if deadlines:
        for n in deadlines[:5]:
            lines.append(f"- {n.title}: Last Date {n.application_end}")
    else:
        lines.append("- No verified deadlines recorded yet.")

    lines.append("\n4. Newly Detected Official Notices:")
    if notices:
        for n in notices[:5]:
            lines.append(f"- {n.title} (Vacancies: {n.vacancy_details})")
    else:
        lines.append("- None recorded yet.")

    lines.append("\n5. Pending Approvals:")
    if pending_approvals:
        for a in pending_approvals:
            lines.append(f"- #{a.id}: {a.summary} -> {a.target}")
    else:
        lines.append("- None.")

    lines.append("\n6. Important Tasks:")
    if important_tasks:
        for t in important_tasks:
            lines.append(f"- [{t.priority.upper()}] {t.title}")
    else:
        lines.append("- No high/urgent pending tasks.")

    return "\n".join(lines)


def _execute_with_session(
    job_name: str,
    session_factory: Callable[[], Session],
    fn: Callable[[Session], None],
) -> bool:
    started = time_mod.monotonic()
    db: Optional[Session] = None
    try:
        db = session_factory()
        fn(db)
        elapsed_ms = int((time_mod.monotonic() - started) * 1000)
        logger.info("Job '%s' completed in %dms.", job_name, elapsed_ms)
        return True
    except Exception as exc:
        elapsed_ms = int((time_mod.monotonic() - started) * 1000)
        logger.error("Job '%s' failed after %dms (%s).", job_name, elapsed_ms, type(exc).__name__)
        return False
    finally:
        if db is not None:
            db.close()


def run_notification_dispatcher_job(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    now_utc: Optional[datetime] = None,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
) -> bool:
    def _work(db: Session) -> None:
        now = _as_utc(now_utc or datetime.now(timezone.utc))
        process_due_reminders(db, now_utc=now, adapters=adapters)
        process_due_notifications(db, now_utc=now, adapters=adapters)

    return _execute_with_session("notification_dispatcher", session_factory, _work)


def run_morning_briefing_job(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    now_utc: Optional[datetime] = None,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
) -> bool:
    def _work(db: Session) -> None:
        now = _as_utc(now_utc or datetime.now(timezone.utc))
        ist_date = now.astimezone(IST).strftime("%Y-%m-%d")
        body = build_morning_briefing(db, now_utc=now)
        for ch in _active_delivery_channels():
            notif, created = create_notification(
                db,
                title=f"VISION Morning Briefing ({ist_date})",
                message=body,
                channel=ch,
                source_agent="secretary_agent",
                priority=NotificationPriority.HIGH.value,
                idempotency_key=f"morning-briefing-{ist_date}-{ch}",
            )
            if created or notif.status != "SENT":
                deliver_notification(db, notif.id, adapters=adapters, now_utc=now)

    return _execute_with_session("morning_briefing", session_factory, _work)


def run_official_scan_job(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    now_utc: Optional[datetime] = None,
    http_session=None,
) -> bool:
    def _work(db: Session) -> None:
        now = _as_utc(now_utc or datetime.now(timezone.utc))
        sources = seed_official_sources(db)
        for src in sources:
            if src.is_enabled:
                check_source(db, src.id, http_session=http_session, force=False, now_utc=now)

    return _execute_with_session("official_exam_scan", session_factory, _work)


def run_job_discovery_job(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    now_utc: Optional[datetime] = None,
    http_session=None,
) -> bool:
    def _work(db: Session) -> None:
        now = _as_utc(now_utc or datetime.now(timezone.utc))
        run_job_discovery_scan(db, http_session=http_session, force=False, now_utc=now)

    return _execute_with_session("job_discovery_scan", session_factory, _work)


def run_daily_review_job(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    now_utc: Optional[datetime] = None,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
) -> bool:
    def _work(db: Session) -> None:
        now = _as_utc(now_utc or datetime.now(timezone.utc))
        ist_date = now.astimezone(IST).strftime("%Y-%m-%d")
        completed_today = (
            db.query(Reminder)
            .filter(Reminder.status == ReminderStatus.COMPLETED.value)
            .count()
        )
        pending_tasks = (
            db.query(Task)
            .filter(Task.status.in_([TaskStatus.PENDING.value, TaskStatus.IN_PROGRESS.value]))
            .count()
        )
        body = (
            f"Daily Progress Check ({ist_date} IST):\n"
            f"- Completed reminders (total): {completed_today}\n"
            f"- Open tasks remaining: {pending_tasks}"
        )
        for ch in _active_delivery_channels():
            notif, created = create_notification(
                db,
                title=f"VISION Daily Review ({ist_date})",
                message=body,
                channel=ch,
                source_agent="secretary_agent",
                priority=NotificationPriority.MEDIUM.value,
                idempotency_key=f"daily-review-{ist_date}-{ch}",
            )
            if created or notif.status != "SENT":
                deliver_notification(db, notif.id, adapters=adapters, now_utc=now)

    return _execute_with_session("daily_review", session_factory, _work)


def run_weekly_review_job(
    session_factory: Callable[[], Session] = SessionLocal,
    *,
    now_utc: Optional[datetime] = None,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
) -> bool:
    def _work(db: Session) -> None:
        now = _as_utc(now_utc or datetime.now(timezone.utc))
        ist_now = now.astimezone(IST)
        iso_year, iso_week, _ = ist_now.isocalendar()
        week_key = f"{iso_year}-W{iso_week:02d}"
        notices_count = (
            db.query(OfficialNotice)
            .filter(OfficialNotice.detected_at >= now - timedelta(days=7))
            .count()
        )
        pending_approvals = (
            db.query(Approval)
            .filter(Approval.status == ApprovalStatus.PENDING_APPROVAL.value)
            .count()
        )
        body = (
            f"Weekly Review ({week_key} IST):\n"
            f"- Official notices detected in last 7 days: {notices_count}\n"
            f"- Pending approvals awaiting your decision: {pending_approvals}"
        )
        for ch in _active_delivery_channels():
            notif, created = create_notification(
                db,
                title=f"VISION Weekly Review ({week_key})",
                message=body,
                channel=ch,
                source_agent="secretary_agent",
                priority=NotificationPriority.MEDIUM.value,
                idempotency_key=f"weekly-review-{week_key}-{ch}",
            )
            if created or notif.status != "SENT":
                deliver_notification(db, notif.id, adapters=adapters, now_utc=now)

    return _execute_with_session("weekly_review", session_factory, _work)
