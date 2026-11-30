"""Services for conversation history, long-term agent memory, clarifications, and export."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.core import (
    AgentMemory,
    ClarificationStatus,
    ConversationMessage,
    PendingClarification,
)
from app.security.audit import record_audit
from app.services.profile_service import get_or_create_profile


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# --- Conversation History (separate from long-term memory) ---

def add_conversation_message(
    db: Session,
    *,
    channel: str,
    role: str,
    content: str,
    intent: str = "general",
    language: str = "en",
    mode: str = "fallback",
    model_used: str = "local-safe-fallback",
) -> ConversationMessage:
    msg = ConversationMessage(
        channel=channel,
        role=role,
        content=content,
        intent=intent,
        language=language,
        mode=mode,
        model_used=model_used,
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return msg


def list_conversation_messages(
    db: Session,
    limit: int = 40,
    channel: Optional[str] = None,
) -> list[ConversationMessage]:
    safe_limit = max(1, min(limit, 200))
    query = db.query(ConversationMessage)
    if channel:
        query = query.filter(ConversationMessage.channel == channel)
    rows = query.order_by(ConversationMessage.id.desc()).limit(safe_limit).all()
    return list(reversed(rows))


def clear_conversation_history(db: Session, actor: str = "dashboard") -> int:
    count = db.query(ConversationMessage).delete()
    record_audit(
        db,
        actor=actor,
        action="conversation_history.cleared",
        entity_type="conversation_messages",
        entity_id="all",
        details=f"Cleared {count} conversation message(s)",
    )
    db.commit()
    return count


# --- Long-Term Agent Memory ---

def list_memories(
    db: Session,
    search: Optional[str] = None,
    category: Optional[str] = None,
    pinned_only: bool = False,
) -> list[AgentMemory]:
    query = db.query(AgentMemory)
    if category:
        query = query.filter(AgentMemory.category == category)
    if pinned_only:
        query = query.filter(AgentMemory.is_pinned.is_(True))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                AgentMemory.memory_key.ilike(pattern),
                AgentMemory.memory_value.ilike(pattern),
                AgentMemory.agent_name.ilike(pattern),
            )
        )
    return query.order_by(AgentMemory.is_pinned.desc(), AgentMemory.updated_at.desc()).all()


def upsert_memory(
    db: Session,
    *,
    agent_name: str,
    memory_key: str,
    memory_value: str,
    category: str = "fact",
    is_pinned: bool = False,
    source_channel: str = "dashboard",
    actor: str = "dashboard",
) -> AgentMemory:
    existing = (
        db.query(AgentMemory)
        .filter(AgentMemory.agent_name == agent_name, AgentMemory.memory_key == memory_key)
        .first()
    )
    if existing is not None:
        existing.memory_value = memory_value
        existing.category = category
        existing.is_pinned = is_pinned
        existing.source_channel = source_channel
        record_audit(
            db,
            actor=actor,
            action="memory.updated",
            entity_type="agent_memory",
            entity_id=existing.id,
            details=f"{agent_name}:{memory_key} (pinned={is_pinned})",
        )
        db.commit()
        db.refresh(existing)
        return existing

    mem = AgentMemory(
        agent_name=agent_name,
        memory_key=memory_key,
        memory_value=memory_value,
        category=category,
        is_pinned=is_pinned,
        source_channel=source_channel,
    )
    db.add(mem)
    db.flush()
    record_audit(
        db,
        actor=actor,
        action="memory.created",
        entity_type="agent_memory",
        entity_id=mem.id,
        details=f"{agent_name}:{memory_key} ({category})",
    )
    db.commit()
    db.refresh(mem)
    return mem


def update_memory(
    db: Session,
    memory_id: int,
    *,
    memory_value: Optional[str] = None,
    category: Optional[str] = None,
    is_pinned: Optional[bool] = None,
    actor: str = "dashboard",
) -> AgentMemory:
    mem = db.get(AgentMemory, memory_id)
    if mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory fact not found")
    if memory_value is not None:
        mem.memory_value = memory_value
    if category is not None:
        mem.category = category
    if is_pinned is not None:
        mem.is_pinned = is_pinned

    record_audit(
        db,
        actor=actor,
        action="memory.edited",
        entity_type="agent_memory",
        entity_id=mem.id,
        details=f"{mem.agent_name}:{mem.memory_key} (pinned={mem.is_pinned})",
    )
    db.commit()
    db.refresh(mem)
    return mem


def delete_memory(db: Session, memory_id: int, actor: str = "dashboard") -> None:
    mem = db.get(AgentMemory, memory_id)
    if mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory fact not found")
    record_audit(
        db,
        actor=actor,
        action="memory.deleted",
        entity_type="agent_memory",
        entity_id=mem.id,
        details=f"{mem.agent_name}:{mem.memory_key}",
    )
    db.delete(mem)
    db.commit()


def clear_all_memories(db: Session, actor: str = "dashboard") -> int:
    count = db.query(AgentMemory).delete()
    record_audit(
        db,
        actor=actor,
        action="memory.cleared_all",
        entity_type="agent_memory",
        entity_id="all",
        details=f"Cleared {count} long-term memory fact(s)",
    )
    db.commit()
    return count


def export_user_data(db: Session, actor: str = "dashboard") -> dict[str, Any]:
    """Export profile, long-term memories, and conversation history as JSON-serializable dict."""
    profile = get_or_create_profile(db)
    memories = list_memories(db)
    conversations = db.query(ConversationMessage).order_by(ConversationMessage.id.asc()).all()

    record_audit(
        db,
        actor=actor,
        action="data.exported",
        entity_type="user_data",
        entity_id=profile.id,
        details=f"Exported profile, {len(memories)} memories, {len(conversations)} messages",
    )
    db.commit()

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "full_name": profile.full_name,
            "education": profile.education,
            "current_status": profile.current_status,
            "expected_graduation": profile.expected_graduation,
            "career_interests": profile.career_interests,
            "job_preference": profile.job_preference,
            "salary_preference": profile.salary_preference,
            "government_exam_interests": profile.government_exam_interests,
            "primary_exam": profile.primary_exam,
            "daily_exam_study_hours": profile.daily_exam_study_hours,
            "study_strategy": profile.study_strategy,
            "interview_practice": profile.interview_practice,
            "eligibility_strict_mode": profile.eligibility_strict_mode,
            "timezone": profile.timezone,
            "skills": profile.skills,
        },
        "memories": [
            {
                "id": m.id,
                "agent_name": m.agent_name,
                "memory_key": m.memory_key,
                "memory_value": m.memory_value,
                "category": m.category,
                "is_pinned": m.is_pinned,
                "source_channel": m.source_channel,
                "updated_at": m.updated_at.isoformat() if m.updated_at else None,
            }
            for m in memories
        ],
        "conversations": [
            {
                "id": c.id,
                "channel": c.channel,
                "role": c.role,
                "content": c.content,
                "intent": c.intent,
                "language": c.language,
                "mode": c.mode,
                "model_used": c.model_used,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in conversations
        ],
    }


# --- Structured Pending Clarifications ---

def expire_stale_clarifications(db: Session) -> None:
    now = datetime.now(timezone.utc)
    pending = (
        db.query(PendingClarification)
        .filter(PendingClarification.status == ClarificationStatus.PENDING.value)
        .all()
    )
    changed = False
    for item in pending:
        if _as_utc(item.expires_at) <= now:
            item.status = ClarificationStatus.EXPIRED.value
            changed = True
    if changed:
        db.commit()


def create_clarification(
    db: Session,
    *,
    original_request: str,
    intent: str,
    missing_fields: list[str],
    question_asked: str,
    source_channel: str = "dashboard",
    expires_in_hours: int = 24,
) -> PendingClarification:
    expire_stale_clarifications(db)
    now = datetime.now(timezone.utc)
    item = PendingClarification(
        original_request=original_request,
        intent=intent,
        missing_fields_json=json.dumps(missing_fields, ensure_ascii=False),
        question_asked=question_asked,
        source_channel=source_channel,
        status=ClarificationStatus.PENDING.value,
        expires_at=now + timedelta(hours=expires_in_hours),
    )
    db.add(item)
    db.flush()
    record_audit(
        db,
        actor=source_channel,
        action="clarification.created",
        entity_type="pending_clarification",
        entity_id=item.id,
        details=f"Missing: {', '.join(missing_fields)}",
    )
    db.commit()
    db.refresh(item)
    return item


def get_active_clarification(db: Session) -> Optional[PendingClarification]:
    expire_stale_clarifications(db)
    return (
        db.query(PendingClarification)
        .filter(PendingClarification.status == ClarificationStatus.PENDING.value)
        .order_by(PendingClarification.id.desc())
        .first()
    )


def resolve_clarification(
    db: Session,
    clarification_id: int,
    *,
    resolved_answer: str,
    resolved_channel: str = "dashboard",
) -> PendingClarification:
    expire_stale_clarifications(db)
    item = db.get(PendingClarification, clarification_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clarification not found")
    if item.status != ClarificationStatus.PENDING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Clarification is {item.status}, cannot resolve",
        )
    item.resolved_answer = resolved_answer
    item.resolved_channel = resolved_channel
    item.status = ClarificationStatus.RESOLVED.value
    item.resolved_at = datetime.now(timezone.utc)
    record_audit(
        db,
        actor=resolved_channel,
        action="clarification.resolved",
        entity_type="pending_clarification",
        entity_id=item.id,
        details=f"Resolved from {resolved_channel}",
    )
    db.commit()
    db.refresh(item)
    return item


def list_clarifications(db: Session, status_filter: Optional[str] = None) -> list[PendingClarification]:
    expire_stale_clarifications(db)
    query = db.query(PendingClarification)
    if status_filter:
        query = query.filter(PendingClarification.status == status_filter)
    return query.order_by(PendingClarification.id.desc()).all()
