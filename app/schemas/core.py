"""Pydantic schemas for VISION Core v0.1 API."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class ResumeOut(BaseModel):
    id: int
    label: str
    original_filename: str
    mime_type: str
    file_size: int
    extracted_text: str
    extracted_data: dict[str, Any]
    is_primary: bool
    parsing_status: str
    parsing_error: str
    created_at: datetime
    updated_at: datetime


class ResumeUpdateRequest(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=120)
    extracted_data: Optional[dict[str, Any]] = None


class CandidateProfileOut(BaseModel):
    id: int
    name: str
    email: str
    phone: str
    qualification: str
    degree: str
    specialization: str
    college: str
    university: str
    academic_status: str
    expected_graduation_year: int
    technical_skills: list[str]
    programming_skills: list[str]
    projects: list[str]
    internships: list[str]
    certifications: list[str]
    experience_level: str
    preferred_domains: list[str]
    preferred_locations: list[str]
    preferred_work_modes: list[str]
    minimum_salary_inr: int
    created_at: datetime
    updated_at: datetime


class CandidateProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=40)
    qualification: Optional[str] = Field(default=None, min_length=1, max_length=120)
    degree: Optional[str] = Field(default=None, min_length=1, max_length=120)
    specialization: Optional[str] = Field(default=None, min_length=1, max_length=200)
    college: Optional[str] = Field(default=None, max_length=255)
    university: Optional[str] = Field(default=None, max_length=255)
    academic_status: Optional[str] = Field(default=None, min_length=1, max_length=120)
    expected_graduation_year: Optional[int] = Field(default=None, ge=2020, le=2035)
    technical_skills: Optional[list[str]] = None
    programming_skills: Optional[list[str]] = None
    projects: Optional[list[str]] = None
    internships: Optional[list[str]] = None
    certifications: Optional[list[str]] = None
    experience_level: Optional[str] = Field(default=None, max_length=64)
    preferred_domains: Optional[list[str]] = None
    preferred_locations: Optional[list[str]] = None
    preferred_work_modes: Optional[list[str]] = None
    minimum_salary_inr: Optional[int] = Field(default=None, ge=0, le=10000000)


class EligibilityEvaluateRequest(BaseModel):
    resume_id: Optional[int] = None
    required_qualification: str = ""
    requires_completed_degree: Optional[bool] = None
    final_year_accepted: Optional[bool] = None
    required_graduation_year: Optional[int] = Field(default=None, ge=2020, le=2035)
    allowed_specializations: list[str] = Field(default_factory=list)
    fresher_accepted: Optional[bool] = None
    min_experience_years: Optional[float] = Field(default=None, ge=0, le=50)
    mandatory_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    other_mandatory_requirements: list[str] = Field(default_factory=list)


class EligibilityCheckOut(BaseModel):
    id: int
    opportunity_id: Optional[int]
    resume_id: Optional[int]
    candidate_profile_id: int
    status: str
    qualification_verdict: str
    matched_requirements: list[str]
    failed_requirements: list[str]
    missing_information: list[str]
    explanation: str
    evidence: dict[str, Any]
    score_total: float = 0.0
    score_breakdown: dict[str, Any] = Field(default_factory=dict)
    suitability_verdict: str = "UNSCORED"
    is_recommended: bool = False
    evaluated_at: datetime


class OpportunityCreate(BaseModel):
    source_name: str = Field(default="manual", max_length=120)
    source_job_id: str = Field(default="", max_length=120)
    company: str = Field(min_length=1, max_length=160)
    role_title: str = Field(min_length=1, max_length=200)
    location: str = Field(default="", max_length=160)
    work_mode: str = Field(default="", max_length=64)
    job_type: str = Field(default="Full-time", max_length=64)
    domain: str = Field(default="", max_length=120)
    salary_min_inr: Optional[int] = Field(default=None, ge=0)
    salary_max_inr: Optional[int] = Field(default=None, ge=0)
    salary_text: str = Field(default="", max_length=120)
    required_qualification: str = Field(default="", max_length=200)
    requires_completed_degree: Optional[bool] = None
    final_year_accepted: Optional[bool] = None
    fresher_accepted: Optional[bool] = None
    min_experience_years: Optional[float] = Field(default=None, ge=0)
    mandatory_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    application_url: str = Field(default="", max_length=500)
    posted_at: str = Field(default="unknown", max_length=64)
    deadline: str = Field(default="unknown", max_length=64)
    description_excerpt: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _validate_salary_range(self):
        if (
            self.salary_min_inr is not None
            and self.salary_max_inr is not None
            and self.salary_min_inr > self.salary_max_inr
        ):
            raise ValueError("salary_min_inr cannot be greater than salary_max_inr")
        return self


class OpportunityOut(BaseModel):
    id: int
    source_name: str
    source_job_id: str
    company: str
    role_title: str
    location: str
    work_mode: str
    job_type: str
    domain: str
    salary_min_inr: Optional[int]
    salary_max_inr: Optional[int]
    salary_text: str
    required_qualification: str
    requires_completed_degree: Optional[bool]
    final_year_accepted: Optional[bool]
    fresher_accepted: Optional[bool]
    min_experience_years: Optional[float]
    mandatory_skills: list[str]
    preferred_skills: list[str]
    application_url: str
    posted_at: str
    deadline: str
    discovered_at: datetime


class OpportunityWithEvaluationOut(BaseModel):
    opportunity: OpportunityOut
    evaluation: EligibilityCheckOut


class OpportunityCreateResponse(BaseModel):
    is_duplicate: bool
    opportunity: OpportunityOut
    evaluation: EligibilityCheckOut


class JobSourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    source_url: str = Field(min_length=8, max_length=500)
    source_type: str = Field(default="company_career", max_length=64)
    allowed_domain: str = Field(min_length=3, max_length=120)
    access_method: str = Field(default="html", pattern="^(api|rss|structured_json|html)$")
    is_enabled: bool = True
    compliance_status: str = Field(default="PERMITTED", max_length=32)
    min_interval_seconds: int = Field(default=3600, ge=60, le=86400)


class JobSourceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    is_enabled: Optional[bool] = None
    compliance_status: Optional[str] = Field(default=None, max_length=32)
    min_interval_seconds: Optional[int] = Field(default=None, ge=60, le=86400)


class JobSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    source_url: str
    source_type: str
    allowed_domain: str
    access_method: str
    is_enabled: bool
    compliance_status: str
    min_interval_seconds: int
    last_checked_at: Optional[datetime]
    last_success_at: Optional[datetime]
    last_scan_status: str
    last_error: str


class JobDiscoveryRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: Optional[int]
    status: str
    jobs_found: int
    new_jobs: int
    updated_jobs: int
    duplicate_jobs: int
    error_message: str
    started_at: datetime
    finished_at: Optional[datetime]


class JobDiscoveryScanRequest(BaseModel):
    source_id: Optional[int] = None
    force: bool = False


class ApplicationDraftRequest(BaseModel):
    opportunity_id: int
    resume_id: Optional[int] = None


class ApplicationUpdateRequest(BaseModel):
    tailored_resume_text: Optional[str] = None
    cover_letter_text: Optional[str] = None
    form_payload: Optional[dict[str, Any]] = None
    notes: Optional[str] = None


class ApplicationPrepareRequest(BaseModel):
    expires_in_hours: int = Field(default=24, ge=1, le=168)


class ApplicationDecisionRequest(BaseModel):
    decision_note: str = Field(default="", max_length=500)
    expected_snapshot_hash: Optional[str] = None


class ApplicationFollowUpRequest(BaseModel):
    remind_at: Optional[datetime] = None
    days_after: Optional[int] = Field(default=None, ge=1, le=90)
    note: str = Field(default="", max_length=500)


class ApplicationEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    event_type: str
    actor: str
    details: str
    created_at: datetime


class ApplicationOut(BaseModel):
    id: int
    opportunity_id: int
    resume_id: Optional[int]
    approval_id: Optional[int]
    company: str
    role_title: str
    application_url: str
    status: str
    tailored_resume_version: int
    tailored_resume_text: str
    cover_letter_version: int
    cover_letter_text: str
    form_payload: dict[str, Any]
    missing_fields: list[str]
    match_summary: dict[str, Any]
    snapshot_hash: str
    portal_reference_id: str
    action_required_reason: str
    failure_reason: str
    notes: str
    approved_at: Optional[datetime]
    submitted_at: Optional[datetime]
    follow_up_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


class ApplicationFollowUpResponse(BaseModel):
    application: ApplicationOut
    reminder_id: int
    created: bool
