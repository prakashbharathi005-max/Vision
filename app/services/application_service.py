"""Application Drafting, Snapshot Integrity, Approval Gate & Tracking Service (Stage 4.4)."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.core import (
    Application,
    ApplicationEvent,
    ApplicationStatus,
    Approval,
    ApprovalStatus,
    EligibilityCheck,
    NotificationPriority,
    Opportunity,
    Resume,
)
from app.schemas.core import ApprovalCreate
from app.security.audit import record_audit
from app.services.approval_service import (
    approve_request,
    create_approval,
    execute_approved_request,
    reject_request,
)
from app.services.candidate_service import get_or_create_candidate_profile
from app.services.job_scoring_service import evaluate_opportunity
from app.services.notification_service import create_notification
from app.services.reminder_service import create_reminder
from app.services.tailoring_service import (
    build_job_resume_match,
    generate_cover_letter,
    generate_tailored_resume,
)


@dataclass
class PortalSubmissionResult:
    status: str  # "SUBMITTED", "NEEDS_USER_ACTION", "FAILED"
    portal_reference_id: str = ""
    reason: str = ""


class PortalSubmissionAdapter(ABC):
    """Abstract portal interaction adapter (mockable; never bypasses CAPTCHA/OTP/legal terms)."""

    @abstractmethod
    def submit(self, application: Application) -> PortalSubmissionResult:
        """Attempt portal submission or hand off to user."""


class ManualHandoffPortalAdapter(PortalSubmissionAdapter):
    """Safe default adapter: hands off to user with prepared package and official application URL."""

    def submit(self, application: Application) -> PortalSubmissionResult:
        return PortalSubmissionResult(
            status="NEEDS_USER_ACTION",
            reason=(
                "Automated portal submission is not enabled for this external site. "
                f"Please complete submission manually at: {application.application_url or 'the official career portal'}."
            ),
        )


def compute_application_snapshot_hash(
    *,
    opportunity_id: int,
    resume_id: Optional[int],
    tailored_resume_text: str,
    cover_letter_text: str,
    form_payload: dict[str, Any],
    application_url: str = "",
    company: str = "",
    role_title: str = "",
    tailored_resume_path: str = "",
) -> str:
    canonical = json.dumps(
        {
            "opportunity_id": opportunity_id,
            "resume_id": resume_id,
            "company": company,
            "role_title": role_title,
            "application_url": application_url,
            "tailored_resume_path": tailored_resume_path,
            "tailored_resume_text": tailored_resume_text,
            "cover_letter_text": cover_letter_text,
            "form_payload": form_payload,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _log_app_event(db: Session, application_id: int, event_type: str, actor: str, details: str) -> None:
    db.add(
        ApplicationEvent(
            application_id=application_id,
            event_type=event_type,
            actor=actor,
            details=details[:1000],
        )
    )


def _get_app_or_404(db: Session, application_id: int) -> Application:
    app_row = db.get(Application, application_id)
    if app_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return app_row


def create_application_draft(
    db: Session,
    *,
    opportunity_id: int,
    resume_id: Optional[int] = None,
    tailored_dir: Optional[Path] = None,
    actor: str = "dashboard",
) -> Application:
    opp = db.get(Opportunity, opportunity_id)
    if opp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Opportunity not found")

    profile = get_or_create_candidate_profile(db)
    if resume_id is None:
        prim = db.query(Resume).filter(Resume.is_primary.is_(True)).first()
        resume_id = prim.id if prim else None
    resume = db.get(Resume, resume_id) if resume_id else None
    if resume_id is not None and resume is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")

    evaluation = (
        db.query(EligibilityCheck)
        .filter(EligibilityCheck.opportunity_id == opp.id)
        .order_by(EligibilityCheck.evaluated_at.desc(), EligibilityCheck.id.desc())
        .first()
    )
    if evaluation is None:
        evaluation = evaluate_opportunity(db, opp.id, resume_id=resume_id, actor=actor)

    match_summary = build_job_resume_match(opp, profile, evaluation, resume=resume)
    tailored_text, tailored_path = generate_tailored_resume(
        opp,
        profile,
        resume=resume,
        tailored_dir=tailored_dir,
    )
    cover_letter = generate_cover_letter(opp, profile, match_summary)

    # Populate ONLY verified fields; clearly mark missing mandatory fields
    form_payload = {
        "full_name": profile.name or "",
        "email": profile.email or "",
        "phone": profile.phone or "",
        "current_qualification": f"{profile.qualification} ({profile.academic_status})",
        "graduation_year": profile.expected_graduation_year,
        "college": profile.college or "",
        "experience_level": profile.experience_level,
        "expected_salary_inr": profile.minimum_salary_inr,
        "current_location": json.loads(profile.preferred_locations_json or "[]")[0] if json.loads(profile.preferred_locations_json or "[]") else "",
        "legal_declarations_consent": "REQUIRES_EXPLICIT_USER_INPUT",
        "privacy_policy_consent": "REQUIRES_EXPLICIT_USER_INPUT",
    }
    missing_fields = [
        f for f in ("full_name", "email", "phone", "college") if not str(form_payload.get(f, "")).strip()
    ]

    snap_hash = compute_application_snapshot_hash(
        opportunity_id=opp.id,
        resume_id=resume_id,
        tailored_resume_text=tailored_text,
        cover_letter_text=cover_letter,
        form_payload=form_payload,
        application_url=opp.application_url,
        company=opp.company,
        role_title=opp.role_title,
        tailored_resume_path=tailored_path,
    )

    app_row = Application(
        opportunity_id=opp.id,
        resume_id=resume_id,
        company=opp.company,
        role_title=opp.role_title,
        application_url=opp.application_url,
        status=ApplicationStatus.DRAFT.value,
        tailored_resume_text=tailored_text,
        tailored_resume_path=tailored_path,
        cover_letter_text=cover_letter,
        form_payload_json=json.dumps(form_payload, ensure_ascii=False),
        missing_fields_json=json.dumps(missing_fields, ensure_ascii=False),
        match_summary_json=json.dumps(match_summary, ensure_ascii=False),
        snapshot_hash=snap_hash,
    )
    db.add(app_row)
    db.flush()
    _log_app_event(db, app_row.id, "DRAFT_CREATED", actor, f"Draft prepared for {opp.company} - {opp.role_title}")
    record_audit(
        db,
        actor=actor,
        action="application.draft_created",
        entity_type="application",
        entity_id=app_row.id,
        details=f"{opp.company} - {opp.role_title}",
    )
    db.commit()
    db.refresh(app_row)
    return app_row


def update_application_draft(
    db: Session,
    application_id: int,
    *,
    tailored_resume_text: Optional[str] = None,
    cover_letter_text: Optional[str] = None,
    form_payload: Optional[dict[str, Any]] = None,
    notes: Optional[str] = None,
    actor: str = "dashboard",
) -> Application:
    app_row = _get_app_or_404(db, application_id)
    if app_row.status in {ApplicationStatus.SUBMITTING.value, ApplicationStatus.SUBMITTED.value}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submitted application cannot be edited.")

    old_hash = app_row.snapshot_hash
    if tailored_resume_text is not None and tailored_resume_text != app_row.tailored_resume_text:
        app_row.tailored_resume_text = tailored_resume_text
        app_row.tailored_resume_version += 1
    if cover_letter_text is not None and cover_letter_text != app_row.cover_letter_text:
        app_row.cover_letter_text = cover_letter_text
        app_row.cover_letter_version += 1
    if form_payload is not None:
        current_form = json.loads(app_row.form_payload_json or "{}")
        current_form.update(form_payload)
        app_row.form_payload_json = json.dumps(current_form, ensure_ascii=False)
        missing = [f for f in ("full_name", "email", "phone", "college") if not str(current_form.get(f, "")).strip()]
        app_row.missing_fields_json = json.dumps(missing, ensure_ascii=False)
    if notes is not None:
        app_row.notes = notes

    new_hash = compute_application_snapshot_hash(
        opportunity_id=app_row.opportunity_id,
        resume_id=app_row.resume_id,
        tailored_resume_text=app_row.tailored_resume_text,
        cover_letter_text=app_row.cover_letter_text,
        form_payload=json.loads(app_row.form_payload_json or "{}"),
        application_url=app_row.application_url,
        company=app_row.company,
        role_title=app_row.role_title,
        tailored_resume_path=app_row.tailored_resume_path,
    )
    app_row.snapshot_hash = new_hash

    # CRITICAL: Any edit after approval invalidates that approval!
    if new_hash != old_hash and app_row.status in {
        ApplicationStatus.APPROVED.value,
        ApplicationStatus.PENDING_APPROVAL.value,
    }:
        if app_row.approval_id is not None:
            appr = db.get(Approval, app_row.approval_id)
            if appr is not None and appr.status in {ApprovalStatus.PENDING_APPROVAL.value, ApprovalStatus.APPROVED.value}:
                appr.status = ApprovalStatus.EXPIRED.value
                appr.decision_note = "Invalidated automatically because application content changed."
        app_row.status = ApplicationStatus.DRAFT.value
        app_row.approved_at = None
        _log_app_event(db, app_row.id, "APPROVAL_INVALIDATED", actor, "Application edited after approval; re-approval required.")
        record_audit(
            db,
            actor=actor,
            action="application.approval_invalidated",
            entity_type="application",
            entity_id=app_row.id,
            details="Snapshot hash changed after edit.",
        )
    else:
        _log_app_event(db, app_row.id, "EDITED", actor, "Application draft updated.")

    db.commit()
    db.refresh(app_row)
    return app_row


def prepare_for_approval(
    db: Session,
    application_id: int,
    *,
    expires_in_hours: int = 24,
    actor: str = "dashboard",
) -> Application:
    app_row = _get_app_or_404(db, application_id)
    if app_row.status in {ApplicationStatus.SUBMITTED.value, ApplicationStatus.SUBMITTING.value}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Application already submitted.")

    missing = json.loads(app_row.missing_fields_json or "[]")
    required_contact = [f for f in ("full_name", "email", "phone") if f in missing]
    if required_contact:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cannot request approval while mandatory fields are missing: {', '.join(required_contact)}",
        )

    appr = create_approval(
        db,
        ApprovalCreate(
            action_type="submit_job_application",
            target=f"{app_row.company} - {app_row.role_title}",
            summary=f"Submit application to {app_row.company} for {app_row.role_title}",
            payload={
                "application_id": app_row.id,
                "opportunity_id": app_row.opportunity_id,
                "snapshot_hash": app_row.snapshot_hash,
                "application_url": app_row.application_url,
            },
            requested_by="job_agent",
            expires_in_hours=expires_in_hours,
            submit_for_approval=True,
        ),
        actor=actor,
    )
    app_row.approval_id = appr.id
    app_row.status = ApplicationStatus.PENDING_APPROVAL.value
    _log_app_event(db, app_row.id, "PREPARED", actor, f"Approval #{appr.id} created (expires {appr.expires_at.isoformat()}).")

    create_notification(
        db,
        title=f"Approval Needed: {app_row.role_title} at {app_row.company}",
        message=(
            f"Application #{app_row.id} is ready for review.\n"
            f"Approval #{appr.id} expires at {appr.expires_at.isoformat()}.\n"
            f"URL: {app_row.application_url}"
        ),
        channel="dashboard",
        source_agent="job_agent",
        priority=NotificationPriority.HIGH.value,
        idempotency_key=f"app-approval-{app_row.id}-{appr.id}",
    )
    db.commit()
    db.refresh(app_row)
    return app_row


def approve_application(
    db: Session,
    application_id: int,
    *,
    decision_note: str = "",
    expected_snapshot_hash: Optional[str] = None,
    actor: str = "owner",
) -> Application:
    app_row = _get_app_or_404(db, application_id)
    if app_row.approval_id is None or app_row.status != ApplicationStatus.PENDING_APPROVAL.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Application is in status '{app_row.status}', expected PENDING_APPROVAL.",
        )
    if expected_snapshot_hash and expected_snapshot_hash != app_row.snapshot_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Application snapshot changed before approval; please review updated preview.",
        )

    approve_request(db, app_row.approval_id, decision_note=decision_note, actor=actor)
    app_row.status = ApplicationStatus.APPROVED.value
    app_row.approved_at = datetime.now(timezone.utc)
    _log_app_event(db, app_row.id, "APPROVED", actor, decision_note or "Explicitly approved by owner.")
    db.commit()
    db.refresh(app_row)
    return app_row


def reject_application(
    db: Session,
    application_id: int,
    *,
    decision_note: str = "",
    actor: str = "owner",
) -> Application:
    app_row = _get_app_or_404(db, application_id)
    if app_row.status in {ApplicationStatus.SUBMITTED.value, ApplicationStatus.SUBMITTING.value}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submitted application cannot be rejected.")
    if app_row.approval_id is not None:
        reject_request(db, app_row.approval_id, decision_note=decision_note, actor=actor)
    app_row.status = ApplicationStatus.REJECTED.value
    _log_app_event(db, app_row.id, "REJECTED", actor, decision_note or "Rejected by owner.")
    db.commit()
    db.refresh(app_row)
    return app_row


def execute_application_submission(
    db: Session,
    application_id: int,
    *,
    portal_adapter: Optional[PortalSubmissionAdapter] = None,
    actor: str = "owner",
) -> Application:
    """
    Strictly verify Approval Gate, expiry, snapshot hash, and submission lock
    before calling the portal adapter.
    """
    app_row = _get_app_or_404(db, application_id)
    if app_row.status in {ApplicationStatus.SUBMITTED.value, ApplicationStatus.SUBMITTING.value}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate submission blocked.")
    if app_row.status != ApplicationStatus.APPROVED.value or app_row.approval_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Approval Gate blocked submission: application status is '{app_row.status}'.",
        )

    appr = db.get(Approval, app_row.approval_id)
    if appr is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Linked approval record missing.")
    if appr.action_type != "submit_job_application":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approval action_type mismatch.")

    appr_payload = json.loads(appr.payload_json or "{}")
    if appr_payload.get("application_id") != app_row.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approval belongs to a different application.",
        )
    if appr_payload.get("snapshot_hash") != app_row.snapshot_hash:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approval snapshot mismatch: application changed after approval.",
        )

    # Atomic lock to prevent concurrent double submission
    claim = db.execute(
        update(Application)
        .where(Application.id == app_row.id, Application.status == ApplicationStatus.APPROVED.value)
        .values(status=ApplicationStatus.SUBMITTING.value)
    )
    db.commit()
    if claim.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Concurrent submission blocked.")

    # Verify & execute approval record (checks expiry & APPROVED state)
    try:
        execute_approved_request(db, appr.id, actor=actor)
    except HTTPException:
        app_row.status = ApplicationStatus.FAILED.value
        app_row.failure_reason = "Approval expired or invalid at execution time."
        _log_app_event(db, app_row.id, "FAILED", actor, app_row.failure_reason)
        db.commit()
        raise

    db.refresh(app_row)
    adapter = portal_adapter or ManualHandoffPortalAdapter()
    try:
        res = adapter.submit(app_row)
    except Exception as exc:
        res = PortalSubmissionResult(status="FAILED", reason=f"Portal adapter error: {type(exc).__name__}")

    if res.status == "SUBMITTED":
        if not res.portal_reference_id.strip():
            app_row.status = ApplicationStatus.NEEDS_USER_ACTION.value
            app_row.action_required_reason = "Portal did not return a confirmation reference ID; please verify manually."
            _log_app_event(db, app_row.id, "NEEDS_USER_ACTION", actor, app_row.action_required_reason)
        else:
            app_row.status = ApplicationStatus.SUBMITTED.value
            app_row.portal_reference_id = res.portal_reference_id.strip()
            app_row.submitted_at = datetime.now(timezone.utc)
            _log_app_event(db, app_row.id, "SUBMITTED", actor, f"Confirmed ref={app_row.portal_reference_id}")
            create_notification(
                db,
                title=f"Application Submitted: {app_row.role_title} at {app_row.company}",
                message=f"Portal Ref: {app_row.portal_reference_id}",
                channel="dashboard",
                source_agent="job_agent",
                priority=NotificationPriority.HIGH.value,
                idempotency_key=f"app-submitted-{app_row.id}",
            )
    elif res.status == "NEEDS_USER_ACTION":
        app_row.status = ApplicationStatus.NEEDS_USER_ACTION.value
        app_row.action_required_reason = res.reason
        _log_app_event(db, app_row.id, "NEEDS_USER_ACTION", actor, res.reason)
        create_notification(
            db,
            title=f"User Action Required: {app_row.role_title} at {app_row.company}",
            message=res.reason,
            channel="dashboard",
            source_agent="job_agent",
            priority=NotificationPriority.URGENT.value,
            idempotency_key=f"app-action-{app_row.id}-{hashlib.sha256(res.reason.encode()).hexdigest()[:12]}",
        )
    else:
        app_row.status = ApplicationStatus.FAILED.value
        app_row.failure_reason = res.reason
        _log_app_event(db, app_row.id, "FAILED", actor, res.reason)

    db.commit()
    db.refresh(app_row)
    return app_row


def schedule_follow_up(
    db: Session,
    application_id: int,
    *,
    remind_at: Optional[datetime] = None,
    days_after: Optional[int] = None,
    note: str = "",
    actor: str = "dashboard",
) -> tuple[Application, int, bool]:
    app_row = _get_app_or_404(db, application_id)
    if remind_at is None and days_after is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Ambiguous follow-up timing: provide 'remind_at' or 'days_after'.",
        )
    target_dt = remind_at or (datetime.now(timezone.utc) + timedelta(days=days_after or 7))
    if target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)

    title = f"Follow up: {app_row.role_title} at {app_row.company}"
    rem, created = create_reminder(
        db,
        title=title,
        message=note or f"Check application status (Ref: {app_row.portal_reference_id or 'N/A'})",
        remind_at=target_dt,
        recurrence="none",
        priority=NotificationPriority.MEDIUM.value,
        channel="dashboard",
        source_agent="job_agent",
        actor=actor,
    )
    app_row.follow_up_at = rem.remind_at
    _log_app_event(db, app_row.id, "FOLLOW_UP_SCHEDULED", actor, f"Reminder #{rem.id} at {rem.remind_at.isoformat()}")
    db.commit()
    db.refresh(app_row)
    return app_row, rem.id, created
