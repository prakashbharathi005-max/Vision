"""Reminder Management Service integrated with Centralized Notification Engine (Stage 3.2)."""

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
import hashlib
import re
from typing import Dict, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.core import NotificationPriority, Reminder, ReminderStatus, Task
from app.security.audit import record_audit
from app.services.notification_service import (
    NotificationChannelAdapter,
    create_notification,
    deliver_notification,
)

VALID_RECURRENCES = {"none", "daily", "weekly", "weekdays", "monthly", "custom"}
WEEKDAY_MAP = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def _as_utc(dt: datetime, tz_name: str = "Asia/Kolkata") -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _compute_dedup_key(title: str, remind_at_utc: datetime, recurrence: str) -> str:
    raw = f"{title.strip().lower()}|{remind_at_utc.replace(second=0, microsecond=0).isoformat()}|{recurrence}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def validate_recurrence(recurrence: str, recurrence_rule: str = "") -> None:
    if recurrence not in VALID_RECURRENCES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid recurrence '{recurrence}'. Must be one of {sorted(VALID_RECURRENCES)}.",
        )
    if recurrence == "custom":
        if not re.match(r"^every_n_(minutes|hours|days):\d+$", recurrence_rule.strip()):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Custom recurrence requires recurrence_rule like 'every_n_days:3' or 'every_n_hours:6'.",
            )


def compute_next_occurrence(
    current_utc: datetime,
    recurrence: str,
    recurrence_rule: str = "",
    tz_name: str = "Asia/Kolkata",
) -> datetime:
    """Compute the next UTC occurrence preserving local wall-clock time in Asia/Kolkata."""
    tz = ZoneInfo(tz_name)
    local_dt = _as_utc(current_utc, tz_name).astimezone(tz)

    if recurrence == "daily":
        next_local = local_dt + timedelta(days=1)
    elif recurrence == "weekly":
        next_local = local_dt + timedelta(days=7)
    elif recurrence == "weekdays":
        next_local = local_dt + timedelta(days=1)
        while next_local.weekday() >= 5:
            next_local += timedelta(days=1)
    elif recurrence == "monthly":
        year = local_dt.year
        month = local_dt.month + 1
        if month > 12:
            month = 1
            year += 1
        last_day = monthrange(year, month)[1]
        next_local = local_dt.replace(year=year, month=month, day=min(local_dt.day, last_day))
    elif recurrence == "custom":
        m = re.match(r"^every_n_(minutes|hours|days):(\d+)$", recurrence_rule.strip())
        if not m:
            raise ValueError(f"Unsupported custom recurrence_rule: {recurrence_rule}")
        unit, amount = m.group(1), int(m.group(2))
        if amount <= 0:
            raise ValueError("Custom recurrence interval must be positive.")
        next_local = local_dt + timedelta(**{unit: amount})
    else:
        raise ValueError(f"Cannot compute next occurrence for recurrence '{recurrence}'")

    return next_local.astimezone(timezone.utc)


def create_reminder(
    db: Session,
    *,
    title: str,
    remind_at: datetime,
    message: str = "",
    recurrence: str = "none",
    recurrence_rule: str = "",
    priority: str = NotificationPriority.MEDIUM.value,
    channel: str = "dashboard",
    task_id: Optional[int] = None,
    source_agent: str = "secretary_agent",
    actor: str = "dashboard",
    tz_name: str = "Asia/Kolkata",
) -> tuple[Reminder, bool]:
    """Create a reminder with duplicate prevention and Asia/Kolkata normalization."""
    validate_recurrence(recurrence, recurrence_rule)
    valid_priorities = {p.value for p in NotificationPriority}
    if priority not in valid_priorities:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid priority '{priority}'.",
        )
    if task_id is not None and db.get(Task, task_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked task not found")

    remind_at_utc = _as_utc(remind_at, tz_name)
    dedup_key = _compute_dedup_key(title, remind_at_utc, recurrence)

    existing = db.query(Reminder).filter(Reminder.dedup_key == dedup_key).first()
    if existing is not None and existing.status in {
        ReminderStatus.ACTIVE.value,
        ReminderStatus.SNOOZED.value,
    }:
        return existing, False

    reminder = Reminder(
        task_id=task_id,
        title=title.strip(),
        message=message,
        remind_at=remind_at_utc,
        recurrence=recurrence,
        recurrence_rule=recurrence_rule,
        priority=priority,
        channel=channel,
        source_agent=source_agent,
        status=ReminderStatus.ACTIVE.value,
        dedup_key=dedup_key,
    )
    db.add(reminder)
    try:
        db.flush()
        record_audit(
            db,
            actor=actor,
            action="reminder.created",
            entity_type="reminder",
            entity_id=reminder.id,
            details=f"{reminder.title} ({recurrence}) at {remind_at_utc.isoformat()}",
        )
        db.commit()
        db.refresh(reminder)
        return reminder, True
    except IntegrityError:
        db.rollback()
        existing = db.query(Reminder).filter(Reminder.dedup_key == dedup_key).first()
        if existing is not None:
            return existing, False
        raise


def list_reminders(
    db: Session,
    view: str = "all",
    now_utc: Optional[datetime] = None,
) -> list[Reminder]:
    now = _as_utc(now_utc or datetime.now(timezone.utc))
    rows = db.query(Reminder).order_by(Reminder.remind_at.asc()).all()
    if view == "completed":
        return [r for r in rows if r.status == ReminderStatus.COMPLETED.value]
    if view == "dismissed":
        return [r for r in rows if r.status == ReminderStatus.DISMISSED.value]
    if view == "upcoming":
        out = []
        for r in rows:
            if r.status in {ReminderStatus.ACTIVE.value, ReminderStatus.SNOOZED.value} and not r.is_sent:
                eff = _as_utc(r.snoozed_until or r.remind_at)
                if eff > now:
                    out.append(r)
        return out
    if view == "overdue":
        out = []
        for r in rows:
            if r.status in {ReminderStatus.ACTIVE.value, ReminderStatus.SNOOZED.value} and not r.is_sent:
                eff = _as_utc(r.snoozed_until or r.remind_at)
                if eff <= now:
                    out.append(r)
        return out
    return rows


def _get_reminder_or_404(db: Session, reminder_id: int) -> Reminder:
    reminder = db.get(Reminder, reminder_id)
    if reminder is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    return reminder


def reschedule_reminder(
    db: Session,
    reminder_id: int,
    new_remind_at: datetime,
    *,
    recurrence: Optional[str] = None,
    recurrence_rule: Optional[str] = None,
    title: Optional[str] = None,
    priority: Optional[str] = None,
    actor: str = "dashboard",
    tz_name: str = "Asia/Kolkata",
) -> Reminder:
    reminder = _get_reminder_or_404(db, reminder_id)
    new_utc = _as_utc(new_remind_at, tz_name)
    if recurrence is not None:
        validate_recurrence(recurrence, recurrence_rule if recurrence_rule is not None else reminder.recurrence_rule)
        reminder.recurrence = recurrence
    if recurrence_rule is not None:
        reminder.recurrence_rule = recurrence_rule
    if title is not None:
        reminder.title = title.strip()
    if priority is not None:
        reminder.priority = priority

    reminder.remind_at = new_utc
    reminder.snoozed_until = None
    reminder.status = ReminderStatus.ACTIVE.value
    reminder.is_sent = False
    reminder.dedup_key = _compute_dedup_key(reminder.title, new_utc, reminder.recurrence)

    record_audit(
        db,
        actor=actor,
        action="reminder.rescheduled",
        entity_type="reminder",
        entity_id=reminder.id,
        details=f"Rescheduled to {new_utc.isoformat()}",
    )
    db.commit()
    db.refresh(reminder)
    return reminder


def snooze_reminder(
    db: Session,
    reminder_id: int,
    *,
    minutes: Optional[int] = None,
    snooze_until: Optional[datetime] = None,
    now_utc: Optional[datetime] = None,
    actor: str = "dashboard",
    tz_name: str = "Asia/Kolkata",
) -> Reminder:
    reminder = _get_reminder_or_404(db, reminder_id)
    now = _as_utc(now_utc or datetime.now(timezone.utc), tz_name)
    if snooze_until is not None:
        target_utc = _as_utc(snooze_until, tz_name)
    elif minutes is not None and minutes > 0:
        target_utc = now + timedelta(minutes=minutes)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide positive 'minutes' or 'snooze_until' to snooze.",
        )

    reminder.status = ReminderStatus.SNOOZED.value
    reminder.snoozed_until = target_utc
    reminder.is_sent = False
    record_audit(
        db,
        actor=actor,
        action="reminder.snoozed",
        entity_type="reminder",
        entity_id=reminder.id,
        details=f"Snoozed until {target_utc.isoformat()}",
    )
    db.commit()
    db.refresh(reminder)
    return reminder


def complete_reminder(db: Session, reminder_id: int, actor: str = "dashboard") -> Reminder:
    reminder = _get_reminder_or_404(db, reminder_id)
    now = datetime.now(timezone.utc)
    reminder.status = ReminderStatus.COMPLETED.value
    reminder.completed_at = now
    reminder.snoozed_until = None
    reminder.is_sent = True
    record_audit(
        db,
        actor=actor,
        action="reminder.completed",
        entity_type="reminder",
        entity_id=reminder.id,
        details=reminder.title,
    )
    db.commit()
    db.refresh(reminder)
    return reminder


def dismiss_reminder(db: Session, reminder_id: int, actor: str = "dashboard") -> Reminder:
    reminder = _get_reminder_or_404(db, reminder_id)
    reminder.status = ReminderStatus.DISMISSED.value
    reminder.snoozed_until = None
    reminder.is_sent = True
    record_audit(
        db,
        actor=actor,
        action="reminder.dismissed",
        entity_type="reminder",
        entity_id=reminder.id,
        details=reminder.title,
    )
    db.commit()
    db.refresh(reminder)
    return reminder


def process_due_reminders(
    db: Session,
    *,
    now_utc: Optional[datetime] = None,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
    tz_name: str = "Asia/Kolkata",
) -> list[Reminder]:
    """
    Dispatch due reminders strictly through the Centralized Notification Engine.
    Advances recurring reminders to their next occurrence and marks one-time reminders sent.
    """
    now = _as_utc(now_utc or datetime.now(timezone.utc), tz_name)
    candidates = (
        db.query(Reminder)
        .filter(
            Reminder.status.in_([ReminderStatus.ACTIVE.value, ReminderStatus.SNOOZED.value]),
            Reminder.is_sent.is_(False),
        )
        .order_by(Reminder.remind_at.asc())
        .all()
    )

    processed: list[Reminder] = []
    for r in candidates:
        effective_due = _as_utc(r.snoozed_until or r.remind_at, tz_name)
        if effective_due > now:
            continue

        idemp_key = f"reminder-{r.id}-{effective_due.replace(second=0, microsecond=0).isoformat()}"
        notif, _ = create_notification(
            db,
            title=f"Reminder: {r.title}",
            message=r.message or r.title,
            channel=r.channel or "dashboard",
            source_agent=r.source_agent or "secretary_agent",
            priority=r.priority or NotificationPriority.MEDIUM.value,
            idempotency_key=idemp_key,
        )
        deliver_notification(db, notif.id, adapters=adapters, now_utc=now)

        if r.recurrence == "none":
            r.is_sent = True
            r.snoozed_until = None
        else:
            next_due = compute_next_occurrence(
                r.remind_at,
                r.recurrence,
                r.recurrence_rule,
                tz_name=tz_name,
            )
            while next_due <= now:
                next_due = compute_next_occurrence(
                    next_due,
                    r.recurrence,
                    r.recurrence_rule,
                    tz_name=tz_name,
                )
            r.remind_at = next_due
            r.snoozed_until = None
            r.status = ReminderStatus.ACTIVE.value
            r.is_sent = False
            r.dedup_key = _compute_dedup_key(r.title, next_due, r.recurrence)

        db.commit()
        db.refresh(r)
        processed.append(r)

    return processed


# --- Natural-Language Reminder Parser (English, Tamil, Tanglish) ---

@dataclass
class ParsedReminderResult:
    title: str = ""
    remind_at_utc: Optional[datetime] = None
    recurrence: str = "none"
    recurrence_rule: str = ""
    needs_clarification: bool = False
    missing_fields: list[str] = field(default_factory=list)
    question: str = ""


def _extract_time_of_day(text: str) -> Optional[time]:
    lower = text.lower()
    # 1. Explicit 12h AM/PM: "7 AM", "8:30 pm"
    m_ampm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", lower)
    if m_ampm:
        hour = int(m_ampm.group(1))
        minute = int(m_ampm.group(2) or 0)
        ampm = m_ampm.group(3)
        if 1 <= hour <= 12 and 0 <= minute <= 59:
            if ampm == "pm" and hour != 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            return time(hour=hour, minute=minute)

    # 2. Explicit 24h HH:MM: "18:30", "07:00"
    m_24 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lower)
    if m_24:
        return time(hour=int(m_24.group(1)), minute=int(m_24.group(2)))

    # 3. Tanglish / Tamil clock: "6 manikku", "6 மணிக்கு"
    m_mani = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(?:manikku|mani|மணிக்கு|மணி)\b", lower)
    if m_mani:
        hour = int(m_mani.group(1))
        minute = int(m_mani.group(2) or 0)
        if 1 <= hour <= 12 and 0 <= minute <= 59:
            is_pm_hint = any(w in lower for w in ("evening", "night", "iravu", "maalai", "மாலை", "இரவு", "pm"))
            is_am_hint = any(w in lower for w in ("morning", "kaalai", "காலை", "am"))
            if is_pm_hint and not is_am_hint and hour != 12:
                hour += 12
            elif is_am_hint and hour == 12:
                hour = 0
            return time(hour=hour, minute=minute)

    return None


def _clean_reminder_title(text: str) -> str:
    cleaned = text.strip()
    patterns = [
        r"\bremind\s+me\s+(?:to\s+)?",
        r"\bset\s+(?:a\s+)?reminder\s+(?:to\s+|for\s+)?",
        r"\bremind\s+pannu\b",
        r"\bremind\s+பண்ணு\b",
        r"\b(?:naalaikku|inniku|tomorrow|today|நாளை|இன்று)\b",
        r"\b(?:morning|evening|night|kaalai|maalai|iravu|காலை|மாலை|இரவு)\b",
        r"\bevery\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|day|week|weekday|month)\b",
        r"\b(?:daily|weekly|weekdays|monthly)\b",
        r"\bafter\s+\d+\s*(?:minutes?|mins?|hours?|hrs?)\b",
        r"\b(?:at\s+)?\d{1,2}(?::\d{2})?\s*(?:am|pm|manikku|mani|மணிக்கு|மணி)\b",
        r"\b(?:at\s+)?([01]?\d|2[0-3]):[0-5]\d\b",
        r"\b\d{4}-\d{2}-\d{2}\b",
    ]
    for pat in patterns:
        cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[\s\.,;:]+", " ", cleaned).strip(" -to")
    return cleaned if cleaned else "Scheduled Reminder"


def parse_natural_reminder(
    text: str,
    *,
    now_utc: Optional[datetime] = None,
    tz_name: str = "Asia/Kolkata",
) -> ParsedReminderResult:
    """
    Parse English, Tamil, and Tanglish reminder requests in Asia/Kolkata.
    Never guesses ambiguous dates or times; returns needs_clarification=True instead.
    """
    tz = ZoneInfo(tz_name)
    now_local = _as_utc(now_utc or datetime.now(timezone.utc), tz_name).astimezone(tz)
    lower = text.lower()
    title = _clean_reminder_title(text)

    # 1. Relative offset: "after 30 minutes", "after 2 hours"
    m_rel = re.search(r"\bafter\s+(\d+)\s*(minutes?|mins?|hours?|hrs?)\b", lower)
    if m_rel:
        amount = int(m_rel.group(1))
        unit = m_rel.group(2)
        delta = timedelta(minutes=amount) if unit.startswith("min") else timedelta(hours=amount)
        target_utc = (now_local + delta).astimezone(timezone.utc)
        return ParsedReminderResult(title=title, remind_at_utc=target_utc, recurrence="none")

    # 2. Detect recurrence
    recurrence = "none"
    target_weekday: Optional[int] = None
    for day_name, wd in WEEKDAY_MAP.items():
        if re.search(rf"\bevery\s+{day_name}\b", lower):
            recurrence = "weekly"
            target_weekday = wd
            break
    if recurrence == "none":
        if any(w in lower for w in ("every day", "daily")):
            recurrence = "daily"
        elif any(w in lower for w in ("every weekday", "weekdays")):
            recurrence = "weekdays"
        elif any(w in lower for w in ("every week", "weekly")):
            recurrence = "weekly"
        elif any(w in lower for w in ("every month", "monthly")):
            recurrence = "monthly"

    # 3. Extract explicit date or day keyword
    explicit_date = None
    m_iso_date = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
    if m_iso_date:
        try:
            explicit_date = datetime.strptime(m_iso_date.group(1), "%Y-%m-%d").date()
        except ValueError:
            explicit_date = None
    elif any(w in lower for w in ("tomorrow", "naalaikku", "நாளை")):
        explicit_date = (now_local + timedelta(days=1)).date()
    elif any(w in lower for w in ("today", "inniku", "இன்று")):
        explicit_date = now_local.date()
    elif target_weekday is not None:
        days_ahead = (target_weekday - now_local.weekday()) % 7
        if days_ahead == 0:
            days_ahead = 7
        explicit_date = (now_local + timedelta(days=days_ahead)).date()
    elif recurrence in {"daily", "weekdays", "weekly", "monthly"}:
        explicit_date = now_local.date()

    # 4. Extract explicit clock time
    parsed_time = _extract_time_of_day(text)

    missing: list[str] = []
    if explicit_date is None:
        missing.append("exact_date")
    if parsed_time is None:
        missing.append("exact_time")

    if missing:
        return ParsedReminderResult(
            title=title,
            recurrence=recurrence,
            needs_clarification=True,
            missing_fields=missing,
            question=(
                "The date or time in your reminder is ambiguous. "
                "Please specify the exact date and/or time in IST (for example, '2026-12-02 07:00' or '7:00 AM')."
            ),
        )

    target_local = datetime.combine(explicit_date, parsed_time, tzinfo=tz)
    if recurrence in {"daily", "weekdays", "weekly", "monthly"} and target_local <= now_local:
        target_local = target_local + timedelta(days=1)

    return ParsedReminderResult(
        title=title,
        remind_at_utc=target_local.astimezone(timezone.utc),
        recurrence=recurrence,
    )
