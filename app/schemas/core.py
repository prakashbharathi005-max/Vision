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
    task_id: Optional[int] = None


class ReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: Optional[int]
    title: str
    message: str
    remind_at: datetime
    recurrence: str
    is_sent: bool
    created_at: datetime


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
