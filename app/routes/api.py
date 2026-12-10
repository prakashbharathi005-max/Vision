"""REST API v1 endpoints shared by Web Dashboard and Telegram Bot."""

from datetime import datetime, timezone
import json
from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app import __version__
from app.agents.orchestrator import VisionOrchestrator
from app.config import get_settings
from app.database import get_db
from app.models.core import Application, ApplicationEvent, Approval, AuditLog, EligibilityCheck, JobDiscoveryRun, JobSource, Notification, NotificationStatus, OfficialNotice, OfficialSource, Opportunity, Reminder, SourceCheckLog, Task
from app.schemas.core import (
    ApplicationDecisionRequest,
    ApplicationDraftRequest,
    ApplicationEventOut,
    ApplicationFollowUpRequest,
    ApplicationFollowUpResponse,
    ApplicationOut,
    ApplicationPrepareRequest,
    ApplicationUpdateRequest,
    ApprovalCreate,
    ApprovalDecision,
    ApprovalOut,
    AuditLogOut,
    CandidateProfileOut,
    CandidateProfileUpdate,
    ChatRequest,
    ChatResponse,
    ClarificationOut,
    ConversationMessageOut,
    EligibilityCheckOut,
    EligibilityEvaluateRequest,
    JobDiscoveryRunOut,
    JobDiscoveryScanRequest,
    JobSourceCreate,
    JobSourceOut,
    JobSourceUpdate,
    MemoryCreate,
    MemoryOut,
    MemoryUpdate,
    NotificationOut,
    OfficialNoticeOut,
    OfficialSourceOut,
    OpportunityCreate,
    OpportunityCreateResponse,
    OpportunityOut,
    OpportunityWithEvaluationOut,
    ReminderCreate,
    ReminderOut,
    ReminderParseRequest,
    ReminderParseResponse,
    ReminderRescheduleRequest,
    ReminderSnoozeRequest,
    ReminderUpdate,
    ResumeOut,
    ResumeUpdateRequest,
    SettingsStatusOut,
    SourceStatusDetailOut,
    TaskCreate,
    TaskOut,
    TaskUpdate,
    UserProfileOut,
    UserProfileUpdate,
)
from app.security.audit import record_audit
from app.security.auth import require_authorized_operator
from app.services.application_service import (
    approve_application,
    create_application_draft,
    execute_application_submission,
    prepare_for_approval,
    reject_application,
    schedule_follow_up,
    update_application_draft,
)
from app.services.approval_service import (
    approve_request,
    create_approval,
    execute_approved_request,
    reject_request,
)
from app.services.memory_service import (
    clear_all_memories,
    clear_conversation_history,
    create_clarification,
    delete_memory,
    export_user_data,
    list_clarifications,
    list_conversation_messages,
    list_memories,
    update_memory,
    upsert_memory,
)
from app.services.candidate_service import get_or_create_candidate_profile, update_candidate_profile
from app.services.eligibility_service import evaluate_eligibility
from app.services.job_discovery_service import (
    create_job_source,
    run_job_discovery_scan,
    seed_job_sources,
    update_job_source,
)
from app.services.job_scoring_service import create_or_detect_duplicate_opportunity, evaluate_opportunity
from app.services.notification_service import retry_failed_notification
from app.services.official_monitor_service import seed_official_sources
from app.services.profile_service import get_or_create_profile, update_profile
from app.services.resume_service import (
    delete_resume,
    get_resume_or_404,
    list_resumes,
    reprocess_resume,
    set_primary_resume,
    update_resume_extracted_data,
    upload_resume,
)
from app.services.reminder_service import (
    complete_reminder,
    create_reminder as create_reminder_record,
    dismiss_reminder,
    list_reminders as list_reminders_filtered,
    parse_natural_reminder,
    reschedule_reminder,
    snooze_reminder,
)

public_router = APIRouter(prefix="/api/v1", tags=["vision-api"])
router = APIRouter(
    prefix="/api/v1",
    tags=["vision-api"],
    dependencies=[Depends(require_authorized_operator)],
)
orchestrator = VisionOrchestrator()


@public_router.get("/health")
def health_check() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": __version__,
        "timezone": settings.timezone,
        "gemini_configured": settings.is_gemini_configured,
        "telegram_configured": settings.is_telegram_configured,
    }


@router.get("/profile", response_model=UserProfileOut)
def get_profile(db: Session = Depends(get_db)):
    return get_or_create_profile(db)


@router.put("/profile", response_model=UserProfileOut)
def put_profile(payload: UserProfileUpdate, db: Session = Depends(get_db)):
    return update_profile(db, payload, actor="dashboard")


@router.get("/tasks", response_model=List[TaskOut])
def list_tasks(status_filter: str | None = None, db: Session = Depends(get_db)):
    query = db.query(Task)
    if status_filter:
        query = query.filter(Task.status == status_filter)
    return query.order_by(Task.created_at.desc()).all()


@router.post("/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, db: Session = Depends(get_db)):
    task = Task(
        title=payload.title,
        description=payload.description,
        category=payload.category,
        priority=payload.priority.value,
        due_at=payload.due_at,
        source=payload.source,
    )
    db.add(task)
    db.flush()
    record_audit(
        db,
        actor=payload.source,
        action="task.created",
        entity_type="task",
        entity_id=task.id,
        details=task.title,
    )
    db.commit()
    db.refresh(task)
    return task


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: int, payload: TaskUpdate, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if hasattr(value, "value"):
            value = value.value
        setattr(task, field, value)
    record_audit(
        db,
        actor="dashboard",
        action="task.updated",
        entity_type="task",
        entity_id=task.id,
        details=f"Fields: {', '.join(sorted(updates.keys()))}",
    )
    db.commit()
    db.refresh(task)
    return task


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    record_audit(
        db,
        actor="dashboard",
        action="task.deleted",
        entity_type="task",
        entity_id=task.id,
        details=task.title,
    )
    db.delete(task)
    db.commit()


@router.get("/reminders", response_model=List[ReminderOut])
def list_reminders(view: str = "all", db: Session = Depends(get_db)):
    return list_reminders_filtered(db, view=view)


@router.post("/reminders", response_model=ReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(payload: ReminderCreate, db: Session = Depends(get_db)):
    reminder, _ = create_reminder_record(
        db,
        title=payload.title,
        message=payload.message,
        remind_at=payload.remind_at,
        recurrence=payload.recurrence,
        recurrence_rule=payload.recurrence_rule,
        priority=payload.priority,
        channel=payload.channel,
        task_id=payload.task_id,
        actor=payload.channel,
    )
    return reminder


@router.post("/reminders/parse", response_model=ReminderParseResponse)
def parse_and_create_reminder(payload: ReminderParseRequest, db: Session = Depends(get_db)):
    parsed = parse_natural_reminder(payload.text)
    if parsed.needs_clarification or parsed.remind_at_utc is None:
        clar = create_clarification(
            db,
            original_request=payload.text,
            intent="secretary",
            missing_fields=parsed.missing_fields,
            question_asked=parsed.question,
            source_channel=payload.channel,
        )
        return ReminderParseResponse(
            created=False,
            requires_clarification=True,
            clarification_id=clar.id,
            question=parsed.question,
            reminder=None,
        )
    reminder, created = create_reminder_record(
        db,
        title=parsed.title,
        remind_at=parsed.remind_at_utc,
        recurrence=parsed.recurrence,
        recurrence_rule=parsed.recurrence_rule,
        priority=payload.priority,
        channel=payload.channel,
        actor=payload.channel,
    )
    return ReminderParseResponse(
        created=created,
        requires_clarification=False,
        reminder=reminder,
    )


@router.patch("/reminders/{reminder_id}", response_model=ReminderOut)
def patch_reminder(reminder_id: int, payload: ReminderUpdate, db: Session = Depends(get_db)):
    existing = db.get(Reminder, reminder_id)
    if existing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    return reschedule_reminder(
        db,
        reminder_id,
        new_remind_at=payload.remind_at or existing.remind_at,
        recurrence=payload.recurrence,
        recurrence_rule=payload.recurrence_rule,
        title=payload.title,
        priority=payload.priority,
        actor="dashboard",
    )


@router.post("/reminders/{reminder_id}/snooze", response_model=ReminderOut)
def post_snooze_reminder(
    reminder_id: int,
    payload: ReminderSnoozeRequest,
    db: Session = Depends(get_db),
):
    return snooze_reminder(
        db,
        reminder_id,
        minutes=payload.minutes,
        snooze_until=payload.snooze_until,
        actor="dashboard",
    )


@router.post("/reminders/{reminder_id}/reschedule", response_model=ReminderOut)
def post_reschedule_reminder(
    reminder_id: int,
    payload: ReminderRescheduleRequest,
    db: Session = Depends(get_db),
):
    return reschedule_reminder(
        db,
        reminder_id,
        new_remind_at=payload.remind_at,
        recurrence=payload.recurrence,
        recurrence_rule=payload.recurrence_rule,
        actor="dashboard",
    )


@router.post("/reminders/{reminder_id}/complete", response_model=ReminderOut)
def post_complete_reminder(reminder_id: int, db: Session = Depends(get_db)):
    return complete_reminder(db, reminder_id, actor="dashboard")


@router.post("/reminders/{reminder_id}/dismiss", response_model=ReminderOut)
def post_dismiss_reminder(reminder_id: int, db: Session = Depends(get_db)):
    return dismiss_reminder(db, reminder_id, actor="dashboard")


@router.delete("/reminders/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(reminder_id: int, db: Session = Depends(get_db)):
    reminder = db.get(Reminder, reminder_id)
    if reminder is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    db.delete(reminder)
    db.commit()


@router.get("/notifications/due", response_model=List[ReminderOut])
def get_due_reminders(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    return (
        db.query(Reminder)
        .filter(Reminder.is_sent.is_(False), Reminder.remind_at <= now)
        .order_by(Reminder.remind_at.asc())
        .all()
    )


@router.get("/notifications", response_model=List[NotificationOut])
def list_notifications(
    filter_mode: str = "all",
    priority: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    query = db.query(Notification)
    if filter_mode == "unread":
        query = query.filter(Notification.is_read.is_(False))
    elif filter_mode == "read":
        query = query.filter(Notification.is_read.is_(True))
    elif filter_mode == "failed":
        query = query.filter(Notification.status == NotificationStatus.FAILED.value)
    if priority:
        query = query.filter(Notification.priority == priority)
    safe_limit = max(1, min(limit, 200))
    return query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(safe_limit).all()


@router.post("/notifications/read-all")
def mark_all_notifications_read(db: Session = Depends(get_db)):
    updated = db.query(Notification).filter(Notification.is_read.is_(False)).update({"is_read": True})
    db.commit()
    return {"marked_read": updated}


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_notification_read(notification_id: int, db: Session = Depends(get_db)):
    notif = db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return notif


@router.post("/notifications/{notification_id}/unread", response_model=NotificationOut)
def mark_notification_unread(notification_id: int, db: Session = Depends(get_db)):
    notif = db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    notif.is_read = False
    db.commit()
    db.refresh(notif)
    return notif


@router.post("/notifications/{notification_id}/retry", response_model=NotificationOut)
def post_retry_notification(notification_id: int, db: Session = Depends(get_db)):
    return retry_failed_notification(db, notification_id)


@router.get("/approvals", response_model=List[ApprovalOut], dependencies=[Depends(require_authorized_operator)])
def list_approvals(status_filter: str | None = None, db: Session = Depends(get_db)):
    query = db.query(Approval)
    if status_filter:
        query = query.filter(Approval.status == status_filter)
    return query.order_by(Approval.created_at.desc()).all()


@router.post("/approvals", response_model=ApprovalOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_authorized_operator)])
def post_approval(payload: ApprovalCreate, db: Session = Depends(get_db)):
    return create_approval(db, payload, actor="dashboard")


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalOut, dependencies=[Depends(require_authorized_operator)])
def post_approve(
    approval_id: int,
    payload: ApprovalDecision | None = None,
    db: Session = Depends(get_db),
):
    note = payload.decision_note if payload else ""
    return approve_request(db, approval_id, decision_note=note, actor="owner")


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalOut, dependencies=[Depends(require_authorized_operator)])
def post_reject(
    approval_id: int,
    payload: ApprovalDecision | None = None,
    db: Session = Depends(get_db),
):
    note = payload.decision_note if payload else ""
    return reject_request(db, approval_id, decision_note=note, actor="owner")


@router.post("/approvals/{approval_id}/execute", response_model=ApprovalOut, dependencies=[Depends(require_authorized_operator)])
def post_execute(approval_id: int, db: Session = Depends(get_db)):
    return execute_approved_request(db, approval_id, actor="owner")


@router.post("/assistant/chat", response_model=ChatResponse)
def assistant_chat(payload: ChatRequest, db: Session = Depends(get_db)):
    return orchestrator.handle_message(db, payload.message, channel=payload.channel)


@router.get("/settings", response_model=SettingsStatusOut)
def get_settings_status():
    settings = get_settings()
    return SettingsStatusOut(
        app_name=settings.app_name,
        app_env=settings.app_env,
        host=settings.app_host,
        port=settings.app_port,
        timezone=settings.timezone,
        ai_provider=settings.ai_provider,
        gemini_model=settings.gemini_model,
        gemini_configured=settings.is_gemini_configured,
        telegram_configured=settings.is_telegram_configured,
        telegram_status="enabled" if settings.is_telegram_configured else "disabled (missing credentials)",
        database_backend=settings.database_backend,
    )


@router.get("/audit-logs", response_model=List[AuditLogOut])
def list_audit_logs(limit: int = 50, db: Session = Depends(get_db)):
    safe_limit = max(1, min(limit, 200))
    return db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(safe_limit).all()


@router.get("/memory", response_model=List[MemoryOut])
def get_memories(
    search: str | None = None,
    category: str | None = None,
    pinned_only: bool = False,
    db: Session = Depends(get_db),
):
    return list_memories(db, search=search, category=category, pinned_only=pinned_only)


@router.post("/memory", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
def post_memory(payload: MemoryCreate, db: Session = Depends(get_db)):
    return upsert_memory(
        db,
        agent_name=payload.agent_name,
        memory_key=payload.memory_key,
        memory_value=payload.memory_value,
        category=payload.category,
        is_pinned=payload.is_pinned,
        source_channel=payload.source_channel,
        actor=payload.source_channel,
    )


@router.get("/memory/export")
def get_memory_export(db: Session = Depends(get_db)):
    return export_user_data(db, actor="dashboard")


@router.put("/memory/{memory_id}", response_model=MemoryOut)
def put_memory(memory_id: int, payload: MemoryUpdate, db: Session = Depends(get_db)):
    return update_memory(
        db,
        memory_id,
        memory_value=payload.memory_value,
        category=payload.category,
        is_pinned=payload.is_pinned,
        actor="dashboard",
    )


@router.delete("/memory/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory_item(memory_id: int, db: Session = Depends(get_db)):
    delete_memory(db, memory_id, actor="dashboard")


@router.delete("/memory")
def delete_all_memories(db: Session = Depends(get_db)):
    deleted = clear_all_memories(db, actor="dashboard")
    return {"deleted_memories": deleted}


@router.get("/conversations", response_model=List[ConversationMessageOut])
def get_conversations(
    limit: int = 40,
    channel: str | None = None,
    db: Session = Depends(get_db),
):
    return list_conversation_messages(db, limit=limit, channel=channel)


@router.delete("/conversations")
def delete_conversations(db: Session = Depends(get_db)):
    deleted = clear_conversation_history(db, actor="dashboard")
    return {"deleted_messages": deleted}


@router.get("/clarifications", response_model=List[ClarificationOut])
def get_clarifications(status_filter: str | None = None, db: Session = Depends(get_db)):
    return list_clarifications(db, status_filter=status_filter)


@router.get("/sources", response_model=List[OfficialSourceOut])
def list_official_sources(db: Session = Depends(get_db)):
    return seed_official_sources(db)


@router.get("/sources/updates", response_model=List[OfficialNoticeOut])
def list_official_updates(limit: int = 50, db: Session = Depends(get_db)):
    safe_limit = max(1, min(limit, 200))
    return (
        db.query(OfficialNotice)
        .order_by(OfficialNotice.detected_at.desc(), OfficialNotice.id.desc())
        .limit(safe_limit)
        .all()
    )


@router.get("/sources/{source_id}/status", response_model=SourceStatusDetailOut)
def get_official_source_status(source_id: int, db: Session = Depends(get_db)):
    source = db.get(OfficialSource, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Official source not found")
    logs = (
        db.query(SourceCheckLog)
        .filter(SourceCheckLog.source_id == source_id)
        .order_by(SourceCheckLog.checked_at.desc(), SourceCheckLog.id.desc())
        .limit(10)
        .all()
    )
    return SourceStatusDetailOut(source=source, recent_logs=logs)


# --- Stage 4.1: Resumes, Candidate Profile & Strict Eligibility Engine ---

def _resume_to_out(r) -> ResumeOut:
    return ResumeOut(
        id=r.id,
        label=r.label,
        original_filename=r.original_filename,
        mime_type=r.mime_type,
        file_size=r.file_size,
        extracted_text=r.extracted_text,
        extracted_data=json.loads(r.extracted_data_json or "{}"),
        is_primary=r.is_primary,
        parsing_status=r.parsing_status,
        parsing_error=r.parsing_error,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


def _candidate_to_out(p) -> CandidateProfileOut:
    return CandidateProfileOut(
        id=p.id,
        name=p.name,
        email=p.email,
        phone=p.phone,
        qualification=p.qualification,
        degree=p.degree,
        specialization=p.specialization,
        college=p.college,
        university=p.university,
        academic_status=p.academic_status,
        expected_graduation_year=p.expected_graduation_year,
        technical_skills=json.loads(p.technical_skills_json or "[]"),
        programming_skills=json.loads(p.programming_skills_json or "[]"),
        projects=json.loads(p.projects_json or "[]"),
        internships=json.loads(p.internships_json or "[]"),
        certifications=json.loads(p.certifications_json or "[]"),
        experience_level=p.experience_level,
        preferred_domains=json.loads(p.preferred_domains_json or "[]"),
        preferred_locations=json.loads(p.preferred_locations_json or "[]"),
        preferred_work_modes=json.loads(p.preferred_work_modes_json or "[]"),
        minimum_salary_inr=p.minimum_salary_inr,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


@router.get("/resumes", response_model=List[ResumeOut], dependencies=[Depends(require_authorized_operator)])
def get_resumes(db: Session = Depends(get_db)):
    return [_resume_to_out(r) for r in list_resumes(db)]


@router.post("/resumes", response_model=ResumeOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_authorized_operator)])
async def post_resume(
    file: UploadFile = File(...),
    label: str = Form("Primary Resume"),
    is_primary: bool = Form(False),
    db: Session = Depends(get_db),
):
    content = await file.read()
    r = upload_resume(
        db,
        label=label,
        original_filename=file.filename or "resume.pdf",
        mime_type=file.content_type or "application/pdf",
        file_bytes=content,
        is_primary=is_primary,
        actor="dashboard",
    )
    return _resume_to_out(r)


@router.get("/resumes/{resume_id}", response_model=ResumeOut, dependencies=[Depends(require_authorized_operator)])
def get_resume_detail(resume_id: int, db: Session = Depends(get_db)):
    return _resume_to_out(get_resume_or_404(db, resume_id))


@router.put("/resumes/{resume_id}", response_model=ResumeOut, dependencies=[Depends(require_authorized_operator)])
def put_resume(resume_id: int, payload: ResumeUpdateRequest, db: Session = Depends(get_db)):
    r = update_resume_extracted_data(
        db,
        resume_id,
        label=payload.label,
        extracted_data=payload.extracted_data,
        actor="dashboard",
    )
    return _resume_to_out(r)


@router.delete("/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_authorized_operator)])
def remove_resume(resume_id: int, db: Session = Depends(get_db)):
    delete_resume(db, resume_id, actor="dashboard")


@router.post("/resumes/{resume_id}/reprocess", response_model=ResumeOut, dependencies=[Depends(require_authorized_operator)])
def post_reprocess_resume(resume_id: int, db: Session = Depends(get_db)):
    return _resume_to_out(reprocess_resume(db, resume_id, actor="dashboard"))


@router.post("/resumes/{resume_id}/set-primary", response_model=ResumeOut, dependencies=[Depends(require_authorized_operator)])
def post_set_primary_resume(resume_id: int, db: Session = Depends(get_db)):
    return _resume_to_out(set_primary_resume(db, resume_id, actor="dashboard"))


@router.get("/candidate-profile", response_model=CandidateProfileOut)
def get_candidate_profile(db: Session = Depends(get_db)):
    return _candidate_to_out(get_or_create_candidate_profile(db))


@router.put("/candidate-profile", response_model=CandidateProfileOut)
def put_candidate_profile(payload: CandidateProfileUpdate, db: Session = Depends(get_db)):
    return _candidate_to_out(update_candidate_profile(db, payload, actor="dashboard"))


def _eval_to_out(chk) -> EligibilityCheckOut:
    return EligibilityCheckOut(
        id=chk.id,
        opportunity_id=chk.opportunity_id,
        resume_id=chk.resume_id,
        candidate_profile_id=chk.candidate_profile_id,
        status=chk.status,
        qualification_verdict=chk.qualification_verdict,
        matched_requirements=json.loads(chk.matched_requirements_json or "[]"),
        failed_requirements=json.loads(chk.failed_requirements_json or "[]"),
        missing_information=json.loads(chk.missing_information_json or "[]"),
        explanation=chk.explanation,
        evidence=json.loads(chk.evidence_json or "{}"),
        score_total=chk.score_total,
        score_breakdown=json.loads(chk.score_breakdown_json or "{}"),
        suitability_verdict=chk.suitability_verdict,
        is_recommended=chk.is_recommended,
        evaluated_at=chk.evaluated_at,
    )


def _opp_to_out(o: Opportunity) -> OpportunityOut:
    return OpportunityOut(
        id=o.id,
        source_name=o.source_name,
        source_job_id=o.source_job_id,
        company=o.company,
        role_title=o.role_title,
        location=o.location,
        work_mode=o.work_mode,
        job_type=o.job_type,
        domain=o.domain,
        salary_min_inr=o.salary_min_inr,
        salary_max_inr=o.salary_max_inr,
        salary_text=o.salary_text,
        required_qualification=o.required_qualification,
        requires_completed_degree=o.requires_completed_degree,
        final_year_accepted=o.final_year_accepted,
        fresher_accepted=o.fresher_accepted,
        min_experience_years=o.min_experience_years,
        mandatory_skills=json.loads(o.mandatory_skills_json or "[]"),
        preferred_skills=json.loads(o.preferred_skills_json or "[]"),
        application_url=o.application_url,
        posted_at=o.posted_at,
        deadline=o.deadline,
        discovered_at=o.discovered_at,
    )


@router.post("/eligibility/evaluate", response_model=EligibilityCheckOut)
def post_evaluate_eligibility(payload: EligibilityEvaluateRequest, db: Session = Depends(get_db)):
    return _eval_to_out(evaluate_eligibility(db, payload, actor="dashboard"))


@router.post("/jobs", response_model=OpportunityCreateResponse, status_code=status.HTTP_201_CREATED)
def post_job_opportunity(payload: OpportunityCreate, db: Session = Depends(get_db)):
    opp, chk, is_dup = create_or_detect_duplicate_opportunity(db, payload, actor="dashboard")
    return OpportunityCreateResponse(
        is_duplicate=is_dup,
        opportunity=_opp_to_out(opp),
        evaluation=_eval_to_out(chk),
    )


@router.get("/jobs", response_model=List[OpportunityWithEvaluationOut])
def get_job_opportunities(
    eligibility_status: str | None = None,
    suitability_verdict: str | None = None,
    recommended_only: bool = False,
    domain: str | None = None,
    location: str | None = None,
    source_name: str | None = None,
    fresher_only: bool = False,
    min_salary: int | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
):
    opps = db.query(Opportunity).order_by(Opportunity.discovered_at.desc(), Opportunity.id.desc()).all()
    results: list[OpportunityWithEvaluationOut] = []
    q = (search or "").strip().lower()
    for o in opps:
        if q and q not in f"{o.company} {o.role_title} {o.domain} {o.location} {o.description_excerpt}".lower():
            continue
        if domain and domain.strip().lower() not in f"{o.domain} {o.role_title}".lower():
            continue
        if location and location.strip().lower() not in o.location.lower():
            continue
        if source_name and source_name.strip().lower() not in o.source_name.lower():
            continue
        if fresher_only and o.fresher_accepted is not True and o.final_year_accepted is not True:
            continue
        if min_salary is not None:
            sal = o.salary_max_inr if o.salary_max_inr is not None else o.salary_min_inr
            if sal is None or sal < min_salary:
                continue
        chk = (
            db.query(EligibilityCheck)
            .filter(EligibilityCheck.opportunity_id == o.id)
            .order_by(EligibilityCheck.evaluated_at.desc(), EligibilityCheck.id.desc())
            .first()
        )
        if chk is None:
            chk = evaluate_opportunity(db, o.id, actor="system")
        if eligibility_status and chk.status != eligibility_status:
            continue
        if suitability_verdict and chk.suitability_verdict != suitability_verdict:
            continue
        if recommended_only and not chk.is_recommended:
            continue
        results.append(OpportunityWithEvaluationOut(opportunity=_opp_to_out(o), evaluation=_eval_to_out(chk)))
    results.sort(key=lambda x: (x.evaluation.is_recommended, x.evaluation.score_total), reverse=True)
    return results


@router.get("/jobs/{opportunity_id}", response_model=OpportunityWithEvaluationOut)
def get_job_opportunity_detail(opportunity_id: int, db: Session = Depends(get_db)):
    opp = db.get(Opportunity, opportunity_id)
    if opp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Opportunity not found")
    chk = (
        db.query(EligibilityCheck)
        .filter(EligibilityCheck.opportunity_id == opp.id)
        .order_by(EligibilityCheck.evaluated_at.desc(), EligibilityCheck.id.desc())
        .first()
    )
    if chk is None:
        chk = evaluate_opportunity(db, opp.id, actor="system")
    return OpportunityWithEvaluationOut(opportunity=_opp_to_out(opp), evaluation=_eval_to_out(chk))


@router.post("/jobs/{opportunity_id}/evaluate", response_model=EligibilityCheckOut)
def post_re_evaluate_job(opportunity_id: int, resume_id: int | None = None, db: Session = Depends(get_db)):
    return _eval_to_out(evaluate_opportunity(db, opportunity_id, resume_id=resume_id, actor="dashboard"))


@router.get("/job-sources", response_model=List[JobSourceOut])
def get_job_sources(db: Session = Depends(get_db)):
    return seed_job_sources(db)


@router.post("/job-sources", response_model=JobSourceOut, status_code=status.HTTP_201_CREATED)
def post_job_source(payload: JobSourceCreate, db: Session = Depends(get_db)):
    return create_job_source(db, payload, actor="dashboard")


@router.put("/job-sources/{source_id}", response_model=JobSourceOut)
def put_job_source(source_id: int, payload: JobSourceUpdate, db: Session = Depends(get_db)):
    return update_job_source(db, source_id, payload, actor="dashboard")


@router.post("/job-discovery/scan", response_model=List[JobDiscoveryRunOut])
def post_job_discovery_scan(
    payload: JobDiscoveryScanRequest | None = None,
    db: Session = Depends(get_db),
):
    req = payload or JobDiscoveryScanRequest()
    return run_job_discovery_scan(db, source_id=req.source_id, force=req.force)


@router.get("/job-discovery/status", response_model=List[JobDiscoveryRunOut])
def get_job_discovery_status(limit: int = 20, db: Session = Depends(get_db)):
    safe_limit = max(1, min(limit, 100))
    return (
        db.query(JobDiscoveryRun)
        .order_by(JobDiscoveryRun.started_at.desc(), JobDiscoveryRun.id.desc())
        .limit(safe_limit)
        .all()
    )


# --- Stage 4.4: Tailoring, Application Assistant & Approval-Gated Execution ---

def _app_to_out(a: Application) -> ApplicationOut:
    return ApplicationOut(
        id=a.id,
        opportunity_id=a.opportunity_id,
        resume_id=a.resume_id,
        approval_id=a.approval_id,
        company=a.company,
        role_title=a.role_title,
        application_url=a.application_url,
        status=a.status,
        tailored_resume_version=a.tailored_resume_version,
        tailored_resume_text=a.tailored_resume_text,
        cover_letter_version=a.cover_letter_version,
        cover_letter_text=a.cover_letter_text,
        form_payload=json.loads(a.form_payload_json or "{}"),
        missing_fields=json.loads(a.missing_fields_json or "[]"),
        match_summary=json.loads(a.match_summary_json or "{}"),
        snapshot_hash=a.snapshot_hash,
        portal_reference_id=a.portal_reference_id,
        action_required_reason=a.action_required_reason,
        failure_reason=a.failure_reason,
        notes=a.notes,
        approved_at=a.approved_at,
        submitted_at=a.submitted_at,
        follow_up_at=a.follow_up_at,
        created_at=a.created_at,
        updated_at=a.updated_at,
    )


@router.post("/applications/draft", response_model=ApplicationOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_authorized_operator)])
def post_application_draft(payload: ApplicationDraftRequest, db: Session = Depends(get_db)):
    return _app_to_out(
        create_application_draft(
            db,
            opportunity_id=payload.opportunity_id,
            resume_id=payload.resume_id,
            actor="dashboard",
        )
    )


@router.get("/applications", response_model=List[ApplicationOut], dependencies=[Depends(require_authorized_operator)])
def get_applications(status_filter: str | None = None, db: Session = Depends(get_db)):
    q = db.query(Application)
    if status_filter:
        q = q.filter(Application.status == status_filter)
    return [_app_to_out(a) for a in q.order_by(Application.updated_at.desc(), Application.id.desc()).all()]


@router.get("/applications/{application_id}", response_model=ApplicationOut, dependencies=[Depends(require_authorized_operator)])
def get_application_detail(application_id: int, db: Session = Depends(get_db)):
    row = db.get(Application, application_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return _app_to_out(row)


@router.put("/applications/{application_id}", response_model=ApplicationOut, dependencies=[Depends(require_authorized_operator)])
def put_application_draft(
    application_id: int,
    payload: ApplicationUpdateRequest,
    db: Session = Depends(get_db),
):
    return _app_to_out(
        update_application_draft(
            db,
            application_id,
            tailored_resume_text=payload.tailored_resume_text,
            cover_letter_text=payload.cover_letter_text,
            form_payload=payload.form_payload,
            notes=payload.notes,
            actor="dashboard",
        )
    )


@router.post("/applications/{application_id}/prepare", response_model=ApplicationOut, dependencies=[Depends(require_authorized_operator)])
def post_prepare_application(
    application_id: int,
    payload: ApplicationPrepareRequest | None = None,
    db: Session = Depends(get_db),
):
    req = payload or ApplicationPrepareRequest()
    return _app_to_out(prepare_for_approval(db, application_id, expires_in_hours=req.expires_in_hours, actor="dashboard"))


@router.post("/applications/{application_id}/approve", response_model=ApplicationOut, dependencies=[Depends(require_authorized_operator)])
def post_approve_application(
    application_id: int,
    payload: ApplicationDecisionRequest | None = None,
    db: Session = Depends(get_db),
):
    req = payload or ApplicationDecisionRequest()
    return _app_to_out(
        approve_application(
            db,
            application_id,
            decision_note=req.decision_note,
            expected_snapshot_hash=req.expected_snapshot_hash,
            actor="owner",
        )
    )


@router.post("/applications/{application_id}/reject", response_model=ApplicationOut, dependencies=[Depends(require_authorized_operator)])
def post_reject_application(
    application_id: int,
    payload: ApplicationDecisionRequest | None = None,
    db: Session = Depends(get_db),
):
    req = payload or ApplicationDecisionRequest()
    return _app_to_out(reject_application(db, application_id, decision_note=req.decision_note, actor="owner"))


@router.post("/applications/{application_id}/execute", response_model=ApplicationOut, dependencies=[Depends(require_authorized_operator)])
def post_execute_application(application_id: int, db: Session = Depends(get_db)):
    return _app_to_out(execute_application_submission(db, application_id, actor="owner"))


@router.post("/applications/{application_id}/follow-up", response_model=ApplicationFollowUpResponse, dependencies=[Depends(require_authorized_operator)])
def post_follow_up(
    application_id: int,
    payload: ApplicationFollowUpRequest,
    db: Session = Depends(get_db),
):
    app_row, rem_id, created = schedule_follow_up(
        db,
        application_id,
        remind_at=payload.remind_at,
        days_after=payload.days_after,
        note=payload.note,
        actor="dashboard",
    )
    return ApplicationFollowUpResponse(
        application=_app_to_out(app_row),
        reminder_id=rem_id,
        created=created,
    )


@router.get("/applications/{application_id}/history", response_model=List[ApplicationEventOut], dependencies=[Depends(require_authorized_operator)])
def get_application_history(application_id: int, db: Session = Depends(get_db)):
    if db.get(Application, application_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found")
    return (
        db.query(ApplicationEvent)
        .filter(ApplicationEvent.application_id == application_id)
        .order_by(ApplicationEvent.created_at.asc(), ApplicationEvent.id.asc())
        .all()
    )
