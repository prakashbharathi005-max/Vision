"""Security and audit logging helpers."""

from sqlalchemy.orm import Session

from app.models.core import AuditLog


def record_audit(
    db: Session,
    *,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str | int = "",
    details: str = "",
) -> AuditLog:
    """Persist an audit log entry. Never pass secrets or tokens in details."""
    entry = AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details=details[:2000],
    )
    db.add(entry)
    db.flush()
    return entry
