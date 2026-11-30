"""REST API v1 endpoints shared by Web Dashboard and Telegram Bot."""

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app import __version__
from app.agents.orchestrator import VisionOrchestrator
from app.config import get_settings
from app.database import get_db
from app.models.core import Approval, AuditLog, Reminder, Task
from app.schemas.core import (
    ApprovalCreate,
    ApprovalDecision,
    ApprovalOut,
    AuditLogOut,
    ChatRequest,
    ChatResponse,
    ClarificationOut,
    ConversationMessageOut,
    MemoryCreate,
    MemoryOut,
    MemoryUpdate,
    ReminderCreate,
    ReminderOut,
    SettingsStatusOut,
    TaskCreate,
    TaskOut,
    TaskUpdate,
    UserProfileOut,
    UserProfileUpdate,
)
from app.security.audit import record_audit
from app.services.approval_service import (
    approve_request,
    create_approval,
    execute_approved_request,
    reject_request,
)
from app.services.memory_service import (
    clear_all_memories,
    clear_conversation_history,
    delete_memory,
    export_user_data,
    list_clarifications,
    list_conversation_messages,
    list_memories,
    update_memory,
    upsert_memory,
)
from app.services.profile_service import get_or_create_profile, update_profile

router = APIRouter(prefix="/api/v1", tags=["vision-api"])
orchestrator = VisionOrchestrator()


@router.get("/health")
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
def list_reminders(db: Session = Depends(get_db)):
    return db.query(Reminder).order_by(Reminder.remind_at.asc()).all()


@router.post("/reminders", response_model=ReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(payload: ReminderCreate, db: Session = Depends(get_db)):
    if payload.task_id is not None and db.get(Task, payload.task_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked task not found")
    reminder = Reminder(
        task_id=payload.task_id,
        title=payload.title,
        message=payload.message,
        remind_at=payload.remind_at,
        recurrence=payload.recurrence,
    )
    db.add(reminder)
    db.flush()
    record_audit(
        db,
        actor="dashboard",
        action="reminder.created",
        entity_type="reminder",
        entity_id=reminder.id,
        details=reminder.title,
    )
    db.commit()
    db.refresh(reminder)
    return reminder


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


@router.get("/approvals", response_model=List[ApprovalOut])
def list_approvals(status_filter: str | None = None, db: Session = Depends(get_db)):
    query = db.query(Approval)
    if status_filter:
        query = query.filter(Approval.status == status_filter)
    return query.order_by(Approval.created_at.desc()).all()


@router.post("/approvals", response_model=ApprovalOut, status_code=status.HTTP_201_CREATED)
def post_approval(payload: ApprovalCreate, db: Session = Depends(get_db)):
    return create_approval(db, payload, actor="dashboard")


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
def post_approve(
    approval_id: int,
    payload: ApprovalDecision | None = None,
    db: Session = Depends(get_db),
):
    note = payload.decision_note if payload else ""
    return approve_request(db, approval_id, decision_note=note, actor="owner")


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
def post_reject(
    approval_id: int,
    payload: ApprovalDecision | None = None,
    db: Session = Depends(get_db),
):
    note = payload.decision_note if payload else ""
    return reject_request(db, approval_id, decision_note=note, actor="owner")


@router.post("/approvals/{approval_id}/execute", response_model=ApprovalOut)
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
        database_backend="sqlite",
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
