"""Pydantic schemas for VISION Core v0.1 API."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.core import ApprovalStatus, TaskPriority, TaskStatus


class UserProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    education: str
    current_status: str
    expected_graduation: int
    career_interests: str
    job_preference: str
    salary_preference: str
    government_exam_interests: str
    primary_exam: str
    daily_exam_study_hours: int
    study_strategy: str
    interview_practice: str
    eligibility_strict_mode: bool
    timezone: str
    skills: str
    created_at: datetime
    updated_at: datetime


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    education: Optional[str] = Field(default=None, min_length=1, max_length=255)
    current_status: Optional[str] = Field(default=None, min_length=1, max_length=255)
    expected_graduation: Optional[int] = Field(default=None, ge=2020, le=2035)
    career_interests: Optional[str] = None
    job_preference: Optional[str] = None
    salary_preference: Optional[str] = Field(default=None, max_length=120)
    government_exam_interests: Optional[str] = None
    primary_exam: Optional[str] = Field(default=None, min_length=1, max_length=120)
    daily_exam_study_hours: Optional[int] = Field(default=None, ge=1, le=16)
    study_strategy: Optional[str] = Field(default=None, max_length=255)
    interview_practice: Optional[str] = Field(default=None, max_length=255)
    eligibility_strict_mode: Optional[bool] = None
    timezone: Optional[str] = Field(default=None, max_length=64)
    skills: Optional[str] = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    category: str = Field(default="general", max_length=64)
    priority: TaskPriority = TaskPriority.MEDIUM
    due_at: Optional[datetime] = None
    source: str = Field(default="dashboard", max_length=32)


class TaskUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    category: Optional[str] = Field(default=None, max_length=64)
    priority: Optional[TaskPriority] = None
    status: Optional[TaskStatus] = None
    due_at: Optional[datetime] = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str
    category: str
    priority: str
    status: str
    due_at: Optional[datetime]
    source: str
    created_at: datetime
    updated_at: datetime


class ReminderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    message: str = ""
    remind_at: datetime
    recurrence: str = Field(default="none", max_length=32)
    recurrence_rule: str = Field(default="", max_length=120)
    priority: str = Field(default="medium", max_length=16)
    channel: str = Field(default="dashboard", max_length=32)
    task_id: Optional[int] = None


class ReminderUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    remind_at: Optional[datetime] = None
    recurrence: Optional[str] = Field(default=None, max_length=32)
    recurrence_rule: Optional[str] = Field(default=None, max_length=120)
    priority: Optional[str] = Field(default=None, max_length=16)


class ReminderSnoozeRequest(BaseModel):
    minutes: Optional[int] = Field(default=None, ge=1, le=10080)
    snooze_until: Optional[datetime] = None


class ReminderRescheduleRequest(BaseModel):
    remind_at: datetime
    recurrence: Optional[str] = Field(default=None, max_length=32)
    recurrence_rule: Optional[str] = Field(default=None, max_length=120)


class ReminderParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    channel: str = Field(default="dashboard", max_length=32)
    priority: str = Field(default="medium", max_length=16)


class ReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: Optional[int]
    title: str
    message: str
    remind_at: datetime
    recurrence: str
    recurrence_rule: str = ""
    priority: str = "medium"
    channel: str = "dashboard"
    source_agent: str = "secretary_agent"
    status: str = "ACTIVE"
    snoozed_until: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    is_sent: bool
    created_at: datetime


class ReminderParseResponse(BaseModel):
    created: bool
    requires_clarification: bool
    clarification_id: Optional[int] = None
    question: str = ""
    reminder: Optional[ReminderOut] = None


class ApprovalCreate(BaseModel):
    action_type: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=255)
    summary: str = Field(min_length=1, max_length=255)
    payload: dict[str, Any] = Field(default_factory=dict)
    requested_by: str = Field(default="orchestrator", max_length=64)
    expires_in_hours: int = Field(default=24, ge=1, le=168)
    submit_for_approval: bool = True


class ApprovalDecision(BaseModel):
    decision_note: str = Field(default="", max_length=500)


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action_type: str
    target: str
    summary: str
    payload_json: str
    status: str
    requested_by: str
    decision_note: str
    created_at: datetime
    expires_at: datetime
    decided_at: Optional[datetime]
    executed_at: Optional[datetime]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    channel: str = Field(default="dashboard", max_length=32)


class ChatResponse(BaseModel):
    reply: str
    mode: str
    model: str
    intent: str
    provider: str = "local-fallback"
    language: str = "en"
    requires_clarification: bool = False
    clarification_id: Optional[int] = None


class MemoryCreate(BaseModel):
    agent_name: str = Field(default="orchestrator", min_length=1, max_length=64)
    memory_key: str = Field(min_length=1, max_length=120)
    memory_value: str = Field(min_length=1)
    category: str = Field(default="fact", max_length=64)
    is_pinned: bool = False
    source_channel: str = Field(default="dashboard", max_length=32)


class MemoryUpdate(BaseModel):
    memory_value: Optional[str] = Field(default=None, min_length=1)
    category: Optional[str] = Field(default=None, max_length=64)
    is_pinned: Optional[bool] = None


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_name: str
    memory_key: str
    memory_value: str
    category: str
    is_pinned: bool
    source_channel: str
    created_at: Optional[datetime]
    updated_at: datetime


class ConversationMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    channel: str
    role: str
    content: str
    intent: str
    language: str
    mode: str
    model_used: str
    created_at: datetime


class ClarificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_request: str
    intent: str
    missing_fields_json: str
    question_asked: str
    source_channel: str
    resolved_channel: Optional[str]
    resolved_answer: Optional[str]
    status: str
    created_at: datetime
    expires_at: datetime
    resolved_at: Optional[datetime]


class SettingsStatusOut(BaseModel):
    app_name: str
    app_env: str
    host: str
    port: int
    timezone: str
    ai_provider: str
    gemini_model: str
    gemini_configured: bool
    telegram_configured: bool
    telegram_status: str
    database_backend: str


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    action: str
    entity_type: str
    entity_id: str
    details: str
    created_at: datetime


class OfficialSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    body_name: str
    name: str
    official_url: str
    allowed_domain: str
    category: str
    is_official: bool
    is_enabled: bool
    min_interval_seconds: int
    last_checked_at: Optional[datetime]
    last_success_at: Optional[datetime]
    last_hash: str
    last_status: str
    last_error: str


class OfficialNoticeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    notice_type: str
    title: str
    published_date: str
    vacancy_details: str
    application_start: str
    application_end: str
    document_url: str
    source_url: str
    content_hash: str
    extracted_excerpt: str
    is_confirmed: bool
    detected_at: datetime


class SourceCheckLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int
    status: str
    http_status: Optional[int]
    content_hash: str
    error_message: str
    checked_at: datetime


class SourceStatusDetailOut(BaseModel):
    source: OfficialSourceOut
    recent_logs: list[SourceCheckLogOut]


class NotificationDeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    notification_id: int
    channel: str
    attempt_no: int
    status: str
    error_message: str
    delivered_at: datetime


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    channel: str
    source_agent: str
    priority: str
    title: str
    message: str
    status: str
    retry_count: int
    max_retries: int
    next_retry_at: Optional[datetime]
    deferred_until: Optional[datetime]
    sent_at: Optional[datetime]
    is_read: bool
    created_at: datetime
    deliveries: list[NotificationDeliveryOut] = Field(default_factory=list)
