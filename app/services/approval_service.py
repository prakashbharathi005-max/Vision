"""Approval Gate service enforcing explicit user approval before external actions."""

import json
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.core import Approval, ApprovalStatus
from app.schemas.core import ApprovalCreate
from app.security.audit import record_audit


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_approval(db: Session, payload: ApprovalCreate, actor: str = "dashboard") -> Approval:
    """Create an approval request in DRAFT or PENDING_APPROVAL state."""
    now = datetime.now(timezone.utc)
    initial_status = (
        ApprovalStatus.PENDING_APPROVAL.value
        if payload.submit_for_approval
        else ApprovalStatus.DRAFT.value
    )
    approval = Approval(
        action_type=payload.action_type,
        target=payload.target,
        summary=payload.summary,
        payload_json=json.dumps(payload.payload, ensure_ascii=False),
        status=initial_status,
        requested_by=payload.requested_by,
        expires_at=now + timedelta(hours=payload.expires_in_hours),
    )
    db.add(approval)
    db.flush()
    record_audit(
        db,
        actor=actor,
        action="approval.created",
        entity_type="approval",
        entity_id=approval.id,
        details=f"{approval.action_type} -> {approval.target} ({approval.status})",
    )
    db.commit()
    db.refresh(approval)
    return approval


def _refresh_expiry_if_needed(db: Session, approval: Approval) -> None:
    now = datetime.now(timezone.utc)
    if approval.status in {
        ApprovalStatus.DRAFT.value,
        ApprovalStatus.PENDING_APPROVAL.value,
        ApprovalStatus.APPROVED.value,
    } and _as_utc(approval.expires_at) <= now:
        approval.status = ApprovalStatus.EXPIRED.value
        record_audit(
            db,
            actor="system",
            action="approval.expired",
            entity_type="approval",
            entity_id=approval.id,
            details="Approval expired before execution",
        )
        db.commit()
        db.refresh(approval)


def approve_request(
    db: Session,
    approval_id: int,
    decision_note: str = "",
    actor: str = "owner",
) -> Approval:
    approval = db.get(Approval, approval_id)
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")

    _refresh_expiry_if_needed(db, approval)
    if approval.status == ApprovalStatus.EXPIRED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approval has expired and cannot be approved",
        )
    if approval.status not in {ApprovalStatus.DRAFT.value, ApprovalStatus.PENDING_APPROVAL.value}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot approve request in status {approval.status}",
        )

    approval.status = ApprovalStatus.APPROVED.value
    approval.decision_note = decision_note
    approval.decided_at = datetime.now(timezone.utc)
    record_audit(
        db,
        actor=actor,
        action="approval.approved",
        entity_type="approval",
        entity_id=approval.id,
        details=f"Approved {approval.action_type} for {approval.target}",
    )
    db.commit()
    db.refresh(approval)
    return approval


def reject_request(
    db: Session,
    approval_id: int,
    decision_note: str = "",
    actor: str = "owner",
) -> Approval:
    approval = db.get(Approval, approval_id)
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")

    if approval.status in {ApprovalStatus.COMPLETED.value, ApprovalStatus.EXECUTING.value}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reject request in status {approval.status}",
        )

    approval.status = ApprovalStatus.REJECTED.value
    approval.decision_note = decision_note
    approval.decided_at = datetime.now(timezone.utc)
    record_audit(
        db,
        actor=actor,
        action="approval.rejected",
        entity_type="approval",
        entity_id=approval.id,
        details=f"Rejected {approval.action_type} for {approval.target}",
    )
    db.commit()
    db.refresh(approval)
    return approval


def execute_approved_request(
    db: Session,
    approval_id: int,
    actor: str = "owner",
) -> Approval:
    """
    Verify approval state immediately before execution.
    In Phase 1, external connectors are not active yet, so execution records
    a safe dry-run audit trail without claiming external submission.
    """
    approval = db.get(Approval, approval_id)
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")

    _refresh_expiry_if_needed(db, approval)
    if approval.status != ApprovalStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Approval Gate blocked execution: status is {approval.status}, expected APPROVED",
        )

    approval.status = ApprovalStatus.EXECUTING.value
    db.flush()

    # Phase 1: safe local execution verification (no external network side effects)
    approval.status = ApprovalStatus.COMPLETED.value
    approval.executed_at = datetime.now(timezone.utc)
    record_audit(
        db,
        actor=actor,
        action="approval.executed",
        entity_type="approval",
        entity_id=approval.id,
        details=f"Verified and completed {approval.action_type} -> {approval.target}",
    )
    db.commit()
    db.refresh(approval)
    return approval
