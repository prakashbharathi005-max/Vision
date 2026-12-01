"""Centralized Notification Engine shared by all six VISION agents (Stage 3.1)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Dict, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.core import (
    Notification,
    NotificationDelivery,
    NotificationPriority,
    NotificationStatus,
)
from app.security.audit import record_audit
from app.services.profile_service import get_or_create_profile


@dataclass
class DeliveryResult:
    """Outcome returned by a notification channel adapter."""

    status: str  # "SENT", "FAILED", "UNCERTAIN"
    error_message: str = ""


class NotificationChannelAdapter(ABC):
    """Abstract channel adapter for dashboard, telegram, or future audio channels."""

    channel_name: str = "base"

    @abstractmethod
    def send(self, notification: Notification) -> DeliveryResult:
        """Attempt to deliver the notification on this channel."""


class DashboardChannelAdapter(NotificationChannelAdapter):
    """Local dashboard notification center adapter."""

    channel_name = "dashboard"

    def send(self, notification: Notification) -> DeliveryResult:
        return DeliveryResult(status="SENT")


class StubTelegramChannelAdapter(NotificationChannelAdapter):
    """
    Placeholder Telegram adapter for Stage 3.1.
    Real Telegram sending is intentionally not activated in Stage 3.1.
    """

    channel_name = "telegram"

    def send(self, notification: Notification) -> DeliveryResult:
        return DeliveryResult(
            status="FAILED",
            error_message="Telegram delivery is disabled in Stage 3.1 (stub adapter).",
        )


def default_adapters() -> Dict[str, NotificationChannelAdapter]:
    return {
        "dashboard": DashboardChannelAdapter(),
        "telegram": StubTelegramChannelAdapter(),
    }


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_hhmm(hhmm: str, fallback: time) -> time:
    try:
        parts = hhmm.strip().split(":")
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except (ValueError, IndexError):
        return fallback


def is_in_quiet_hours(
    now_utc: datetime,
    start_hhmm: str,
    end_hhmm: str,
    tz_name: str = "Asia/Kolkata",
) -> bool:
    """Return True if now_utc falls within [start, end) in the target timezone."""
    tz = ZoneInfo(tz_name)
    local_dt = _as_utc(now_utc).astimezone(tz)
    local_t = local_dt.time().replace(second=0, microsecond=0)
    start_t = _parse_hhmm(start_hhmm, time(22, 30))
    end_t = _parse_hhmm(end_hhmm, time(6, 0))

    if start_t == end_t:
        return False
    if start_t < end_t:
        return start_t <= local_t < end_t
    # Midnight-crossing window (e.g., 22:30 -> 06:00)
    return local_t >= start_t or local_t < end_t


def next_quiet_hours_end_utc(
    now_utc: datetime,
    start_hhmm: str,
    end_hhmm: str,
    tz_name: str = "Asia/Kolkata",
) -> datetime:
    """Compute the next UTC datetime when the active quiet-hours window ends."""
    tz = ZoneInfo(tz_name)
    local_dt = _as_utc(now_utc).astimezone(tz)
    end_t = _parse_hhmm(end_hhmm, time(6, 0))
    candidate = local_dt.replace(hour=end_t.hour, minute=end_t.minute, second=0, microsecond=0)
    if candidate <= local_dt:
        candidate = candidate + timedelta(days=1)
    return candidate.astimezone(timezone.utc)


def create_notification(
    db: Session,
    *,
    title: str,
    message: str,
    channel: str = "dashboard",
    source_agent: str = "orchestrator",
    priority: str = NotificationPriority.MEDIUM.value,
    idempotency_key: Optional[str] = None,
    max_retries: int = 3,
) -> tuple[Notification, bool]:
    """
    Create a notification with database-enforced idempotency.
    Returns (notification, created_new_bool).
    """
    valid_priorities = {p.value for p in NotificationPriority}
    if priority not in valid_priorities:
        raise ValueError(f"Invalid priority '{priority}'. Must be one of {sorted(valid_priorities)}")

    if idempotency_key:
        existing = (
            db.query(Notification)
            .filter(Notification.idempotency_key == idempotency_key)
            .first()
        )
        if existing is not None:
            return existing, False

    notif = Notification(
        channel=channel,
        source_agent=source_agent,
        priority=priority,
        idempotency_key=idempotency_key,
        title=title,
        message=message,
        status=NotificationStatus.QUEUED.value,
        max_retries=max(1, max_retries),
    )
    db.add(notif)
    try:
        db.flush()
        record_audit(
            db,
            actor=source_agent,
            action="notification.queued",
            entity_type="notification",
            entity_id=notif.id,
            details=f"[{priority}] {channel}: {title}",
        )
        db.commit()
        db.refresh(notif)
        return notif, True
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            existing = (
                db.query(Notification)
                .filter(Notification.idempotency_key == idempotency_key)
                .first()
            )
            if existing is not None:
                return existing, False
        raise


def deliver_notification(
    db: Session,
    notification_id: int,
    *,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
    now_utc: Optional[datetime] = None,
    base_backoff_seconds: int = 60,
) -> Optional[Notification]:
    """
    Atomically claim and attempt delivery of a single notification.
    Prevents concurrent double-delivery and handles quiet hours, retries, and uncertain outcomes.
    """
    now = _as_utc(now_utc or datetime.now(timezone.utc))
    claimable = (
        NotificationStatus.QUEUED.value,
        NotificationStatus.RETRYING.value,
        NotificationStatus.SUPPRESSED_QUIET_HOURS.value,
    )
    claim_stmt = (
        update(Notification)
        .where(Notification.id == notification_id, Notification.status.in_(claimable))
        .values(status=NotificationStatus.SENDING.value)
    )
    result = db.execute(claim_stmt)
    db.commit()
    if result.rowcount == 0:
        return db.get(Notification, notification_id)

    notif = db.get(Notification, notification_id)
    if notif is None:
        return None

    profile = get_or_create_profile(db)
    if (
        profile.quiet_hours_enabled
        and notif.priority != NotificationPriority.URGENT.value
        and is_in_quiet_hours(
            now,
            profile.quiet_hours_start,
            profile.quiet_hours_end,
            profile.timezone or "Asia/Kolkata",
        )
    ):
        defer_until = next_quiet_hours_end_utc(
            now,
            profile.quiet_hours_start,
            profile.quiet_hours_end,
            profile.timezone or "Asia/Kolkata",
        )
        notif.status = NotificationStatus.SUPPRESSED_QUIET_HOURS.value
        notif.deferred_until = defer_until
        db.add(
            NotificationDelivery(
                notification_id=notif.id,
                channel=notif.channel,
                attempt_no=notif.retry_count + 1,
                status="DEFERRED",
                error_message=f"Deferred until {defer_until.isoformat()} due to quiet hours.",
                delivered_at=now,
            )
        )
        db.commit()
        db.refresh(notif)
        return notif

    channel_map = adapters or default_adapters()
    adapter = channel_map.get(notif.channel)
    if adapter is None:
        outcome = DeliveryResult(status="FAILED", error_message=f"Unknown channel '{notif.channel}'")
    else:
        try:
            outcome = adapter.send(notif)
        except Exception as exc:
            outcome = DeliveryResult(status="FAILED", error_message=type(exc).__name__)

    attempt_no = notif.retry_count + 1

    if outcome.status == "SENT":
        notif.status = NotificationStatus.SENT.value
        notif.sent_at = now
        notif.next_retry_at = None
        notif.deferred_until = None
        db.add(
            NotificationDelivery(
                notification_id=notif.id,
                channel=notif.channel,
                attempt_no=attempt_no,
                status="SENT",
                error_message="",
                delivered_at=now,
            )
        )
        record_audit(
            db,
            actor="notification_engine",
            action="notification.sent",
            entity_type="notification",
            entity_id=notif.id,
            details=f"Channel={notif.channel}, Attempt={attempt_no}",
        )
    elif outcome.status == "UNCERTAIN":
        # Uncertain network outcome: do NOT auto-retry to avoid duplicate Telegram messages.
        notif.status = NotificationStatus.UNCERTAIN.value
        db.add(
            NotificationDelivery(
                notification_id=notif.id,
                channel=notif.channel,
                attempt_no=attempt_no,
                status="UNCERTAIN",
                error_message=outcome.error_message[:500],
                delivered_at=now,
            )
        )
        record_audit(
            db,
            actor="notification_engine",
            action="notification.uncertain",
            entity_type="notification",
            entity_id=notif.id,
            details=f"Uncertain outcome on {notif.channel}; auto-retry paused to prevent duplicates",
        )
    else:
        notif.retry_count = attempt_no
        if notif.retry_count >= notif.max_retries:
            notif.status = NotificationStatus.FAILED.value
            notif.next_retry_at = None
            delivery_status = "FAILED"
            record_audit(
                db,
                actor="notification_engine",
                action="notification.failed",
                entity_type="notification",
                entity_id=notif.id,
                details=f"Max retries ({notif.max_retries}) reached on {notif.channel}",
            )
        else:
            delay_seconds = base_backoff_seconds * (2 ** (notif.retry_count - 1))
            notif.status = NotificationStatus.RETRYING.value
            notif.next_retry_at = now + timedelta(seconds=delay_seconds)
            delivery_status = "RETRYING"
        db.add(
            NotificationDelivery(
                notification_id=notif.id,
                channel=notif.channel,
                attempt_no=attempt_no,
                status=delivery_status,
                error_message=outcome.error_message[:500],
                delivered_at=now,
            )
        )

    db.commit()
    db.refresh(notif)
    return notif


def process_due_notifications(
    db: Session,
    *,
    adapters: Optional[Dict[str, NotificationChannelAdapter]] = None,
    now_utc: Optional[datetime] = None,
    base_backoff_seconds: int = 60,
) -> list[Notification]:
    """Process all queued, retry-due, and quiet-hours-expired notifications."""
    now = _as_utc(now_utc or datetime.now(timezone.utc))
    candidates = (
        db.query(Notification)
        .filter(
            Notification.status.in_(
                [
                    NotificationStatus.QUEUED.value,
                    NotificationStatus.RETRYING.value,
                    NotificationStatus.SUPPRESSED_QUIET_HOURS.value,
                ]
            )
        )
        .order_by(Notification.id.asc())
        .all()
    )

    processed: list[Notification] = []
    for item in candidates:
        if item.status == NotificationStatus.RETRYING.value and item.next_retry_at:
            if _as_utc(item.next_retry_at) > now:
                continue
        if item.status == NotificationStatus.SUPPRESSED_QUIET_HOURS.value and item.deferred_until:
            if _as_utc(item.deferred_until) > now:
                continue
        updated = deliver_notification(
            db,
            item.id,
            adapters=adapters,
            now_utc=now,
            base_backoff_seconds=base_backoff_seconds,
        )
        if updated is not None:
            processed.append(updated)
    return processed


def get_delivery_history(db: Session, notification_id: int) -> list[NotificationDelivery]:
    return (
        db.query(NotificationDelivery)
        .filter(NotificationDelivery.notification_id == notification_id)
        .order_by(NotificationDelivery.attempt_no.asc(), NotificationDelivery.id.asc())
        .all()
    )
