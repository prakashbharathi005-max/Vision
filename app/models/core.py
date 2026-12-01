"""Core SQLAlchemy models for Phase 1 (Profile, Tasks, Reminders, Approvals, Logs)."""

from datetime import datetime, timezone
from enum import Enum

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TaskPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class ApprovalStatus(str, Enum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class UserProfile(Base):
    __tablename__ = "user_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(120), default="VISION Owner")
    education: Mapped[str] = mapped_column(
        String(255),
        default="B.E. Electronics and Communication Engineering",
    )
    current_status: Mapped[str] = mapped_column(
        String(255),
        default="Final-year B.E. ECE – degree pending (expected 2027)",
    )
    expected_graduation: Mapped[int] = mapped_column(Integer, default=2027)
    career_interests: Mapped[str] = mapped_column(
        Text,
        default="Core ECE, hardware, VLSI, PCB design, semiconductor-related opportunities, embedded fundamentals",
    )
    job_preference: Mapped[str] = mapped_column(
        Text,
        default="Fresher opportunities and eligible final-year openings",
    )
    salary_preference: Mapped[str] = mapped_column(
        String(120),
        default="₹20,000–₹30,000 per month",
    )
    government_exam_interests: Mapped[str] = mapped_column(
        Text,
        default="TNPSC Technical Services, TNPSC Group 4, SSC CHSL, SSC CGL, GATE ECE, TNUSRB SI, Railway examinations",
    )
    primary_exam: Mapped[str] = mapped_column(
        String(120),
        default="TNPSC Technical Services",
    )
    daily_exam_study_hours: Mapped[int] = mapped_column(Integer, default=4)
    study_strategy: Mapped[str] = mapped_column(
        String(255),
        default="One primary examination at a time",
    )
    interview_practice: Mapped[str] = mapped_column(
        String(255),
        default="Technical, HR, aptitude and communication",
    )
    eligibility_strict_mode: Mapped[bool] = mapped_column(Boolean, default=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    quiet_hours_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    quiet_hours_start: Mapped[str] = mapped_column(String(5), default="22:30", server_default="22:30")
    quiet_hours_end: Mapped[str] = mapped_column(String(5), default="06:00", server_default="06:00")
    skills: Mapped[str] = mapped_column(
        Text,
        default="Digital Electronics, Analog Circuits, Embedded C, Verilog Basics, PCB Design Basics",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_status_due", "status", "due_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(64), default="general")
    priority: Mapped[str] = mapped_column(String(32), default=TaskPriority.MEDIUM.value)
    status: Mapped[str] = mapped_column(String(32), default=TaskStatus.PENDING.value)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="dashboard")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )

    reminders: Mapped[list["Reminder"]] = relationship(
        "Reminder",
        back_populates="task",
        cascade="all, delete-orphan",
    )


class ReminderStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SNOOZED = "SNOOZED"
    COMPLETED = "COMPLETED"
    DISMISSED = "DISMISSED"


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        Index("ix_reminders_remind_at", "remind_at", "is_sent"),
        Index("ix_reminders_status_remind_at", "status", "remind_at"),
        Index("ix_reminders_dedup_key", "dedup_key", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, default="")
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recurrence: Mapped[str] = mapped_column(String(32), default="none")
    recurrence_rule: Mapped[str] = mapped_column(String(120), default="", server_default="")
    priority: Mapped[str] = mapped_column(String(16), default="medium", server_default="medium")
    channel: Mapped[str] = mapped_column(String(32), default="dashboard", server_default="dashboard")
    source_agent: Mapped[str] = mapped_column(String(64), default="secretary_agent", server_default="secretary_agent")
    status: Mapped[str] = mapped_column(String(32), default=ReminderStatus.ACTIVE.value, server_default="ACTIVE")
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dedup_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    is_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    task: Mapped[Task | None] = relationship("Task", back_populates="reminders")


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        Index("ix_approvals_status_expires", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target: Mapped[str] = mapped_column(String(255), nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(32), default=ApprovalStatus.DRAFT.value)
    requested_by: Mapped[str] = mapped_column(String(64), default="orchestrator")
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NotificationPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class NotificationStatus(str, Enum):
    QUEUED = "QUEUED"
    SENDING = "SENDING"
    SENT = "SENT"
    RETRYING = "RETRYING"
    FAILED = "FAILED"
    SUPPRESSED_QUIET_HOURS = "SUPPRESSED_QUIET_HOURS"
    UNCERTAIN = "UNCERTAIN"


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_status_next_retry", "status", "next_retry_at"),
        Index("ix_notifications_idempotency_key", "idempotency_key", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(32), default="dashboard")
    source_agent: Mapped[str] = mapped_column(String(64), default="orchestrator", server_default="orchestrator")
    priority: Mapped[str] = mapped_column(String(16), default=NotificationPriority.MEDIUM.value, server_default="medium")
    idempotency_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=NotificationStatus.QUEUED.value, server_default="QUEUED")
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_retries: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deferred_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    deliveries: Mapped[list["NotificationDelivery"]] = relationship(
        "NotificationDelivery",
        back_populates="notification",
        cascade="all, delete-orphan",
    )


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        Index("ix_notification_deliveries_notif_id", "notification_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    notification_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("notifications.id", ondelete="CASCADE"),
        nullable=False,
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="")
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    notification: Mapped[Notification] = relationship("Notification", back_populates="deliveries")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), default="system")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentMemory(Base):
    __tablename__ = "agent_memory"
    __table_args__ = (
        Index("ix_agent_memory_agent_key", "agent_name", "memory_key", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    memory_key: Mapped[str] = mapped_column(String(120), nullable=False)
    memory_value: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(64), default="fact", server_default="fact")
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    source_channel: Mapped[str] = mapped_column(String(32), default="dashboard", server_default="dashboard")
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        Index("ix_conversation_messages_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(32), default="dashboard")
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(64), default="general")
    language: Mapped[str] = mapped_column(String(32), default="en")
    mode: Mapped[str] = mapped_column(String(32), default="fallback")
    model_used: Mapped[str] = mapped_column(String(100), default="local-safe-fallback")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClarificationStatus(str, Enum):
    PENDING = "PENDING"
    RESOLVED = "RESOLVED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class PendingClarification(Base):
    __tablename__ = "pending_clarifications"
    __table_args__ = (
        Index("ix_pending_clarifications_status_expires", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_request: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(64), nullable=False)
    missing_fields_json: Mapped[str] = mapped_column(Text, default="[]")
    question_asked: Mapped[str] = mapped_column(Text, nullable=False)
    source_channel: Mapped[str] = mapped_column(String(32), default="dashboard")
    resolved_channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolved_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=ClarificationStatus.PENDING.value)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OfficialSource(Base):
    __tablename__ = "official_sources"
    __table_args__ = (
        Index("ix_official_sources_url", "official_url", unique=True),
        Index("ix_official_sources_body", "body_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    body_name: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    official_url: Mapped[str] = mapped_column(String(500), nullable=False)
    allowed_domain: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="government_exam")
    is_official: Mapped[bool] = mapped_column(Boolean, default=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    min_interval_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_hash: Mapped[str] = mapped_column(String(64), default="")
    last_status: Mapped[str] = mapped_column(String(32), default="NEVER_CHECKED")
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )

    notices: Mapped[list["OfficialNotice"]] = relationship(
        "OfficialNotice",
        back_populates="source",
        cascade="all, delete-orphan",
    )
    check_logs: Mapped[list["SourceCheckLog"]] = relationship(
        "SourceCheckLog",
        back_populates="source",
        cascade="all, delete-orphan",
    )


class OfficialNotice(Base):
    __tablename__ = "official_notices"
    __table_args__ = (
        Index("ix_official_notices_content_hash", "content_hash", unique=True),
        Index("ix_official_notices_source_detected", "source_id", "detected_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("official_sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    notice_type: Mapped[str] = mapped_column(String(32), default="new_notice")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    published_date: Mapped[str] = mapped_column(String(64), default="unknown")
    vacancy_details: Mapped[str] = mapped_column(String(200), default="unknown")
    application_start: Mapped[str] = mapped_column(String(64), default="unknown")
    application_end: Mapped[str] = mapped_column(String(64), default="unknown")
    document_url: Mapped[str] = mapped_column(String(500), default="")
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    extracted_excerpt: Mapped[str] = mapped_column(Text, default="")
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    source: Mapped[OfficialSource] = relationship("OfficialSource", back_populates="notices")


class SourceCheckLog(Base):
    __tablename__ = "source_check_logs"
    __table_args__ = (
        Index("ix_source_check_logs_source_checked", "source_id", "checked_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("official_sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    source: Mapped[OfficialSource] = relationship("OfficialSource", back_populates="check_logs")


class Resume(Base):
    __tablename__ = "resumes"
    __table_args__ = (
        Index("ix_resumes_stored_filename", "stored_filename", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), default="application/pdf")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    extracted_data_json: Mapped[str] = mapped_column(Text, default="{}")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    parsing_status: Mapped[str] = mapped_column(String(32), default="PENDING")
    parsing_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    qualification: Mapped[str] = mapped_column(String(120), default="B.E. ECE")
    degree: Mapped[str] = mapped_column(String(120), default="B.E.")
    specialization: Mapped[str] = mapped_column(
        String(200),
        default="Electronics and Communication Engineering",
    )
    college: Mapped[str] = mapped_column(String(255), default="")
    university: Mapped[str] = mapped_column(String(255), default="")
    academic_status: Mapped[str] = mapped_column(
        String(120),
        default="Final-year student (degree pending)",
    )
    expected_graduation_year: Mapped[int] = mapped_column(Integer, default=2027)
    technical_skills_json: Mapped[str] = mapped_column(
        Text,
        default='["Digital Electronics", "Analog Circuits", "VLSI Basics", "PCB Design", "Embedded Systems"]',
    )
    programming_skills_json: Mapped[str] = mapped_column(
        Text,
        default='["C", "Embedded C", "Verilog", "Python"]',
    )
    projects_json: Mapped[str] = mapped_column(Text, default="[]")
    internships_json: Mapped[str] = mapped_column(Text, default="[]")
    certifications_json: Mapped[str] = mapped_column(Text, default="[]")
    experience_level: Mapped[str] = mapped_column(String(64), default="Fresher")
    preferred_domains_json: Mapped[str] = mapped_column(
        Text,
        default='["Core ECE", "Electronics", "Hardware", "VLSI", "PCB Design", "Semiconductor", "Embedded"]',
    )
    preferred_locations_json: Mapped[str] = mapped_column(Text, default='["Chennai", "Bengaluru", "Remote"]')
    preferred_work_modes_json: Mapped[str] = mapped_column(Text, default='["On-site", "Hybrid", "Remote"]')
    minimum_salary_inr: Mapped[int] = mapped_column(Integer, default=20000)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )


class EligibilityStatus(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"


class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        Index("ix_opportunities_dedup_hash", "dedup_hash", unique=True),
        Index("ix_opportunities_canonical_url", "canonical_url"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_name: Mapped[str] = mapped_column(String(120), default="manual")
    source_job_id: Mapped[str] = mapped_column(String(120), default="")
    company: Mapped[str] = mapped_column(String(160), nullable=False)
    role_title: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str] = mapped_column(String(160), default="")
    work_mode: Mapped[str] = mapped_column(String(64), default="")
    job_type: Mapped[str] = mapped_column(String(64), default="Full-time")
    domain: Mapped[str] = mapped_column(String(120), default="")
    salary_min_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_max_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_text: Mapped[str] = mapped_column(String(120), default="")
    required_qualification: Mapped[str] = mapped_column(String(200), default="")
    requires_completed_degree: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    final_year_accepted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    fresher_accepted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    min_experience_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    mandatory_skills_json: Mapped[str] = mapped_column(Text, default="[]")
    preferred_skills_json: Mapped[str] = mapped_column(Text, default="[]")
    application_url: Mapped[str] = mapped_column(String(500), default="")
    canonical_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dedup_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    posted_at: Mapped[str] = mapped_column(String(64), default="unknown")
    deadline: Mapped[str] = mapped_column(String(64), default="unknown")
    description_excerpt: Mapped[str] = mapped_column(Text, default="")
    discovery_state: Mapped[str] = mapped_column(String(32), default="NEW", server_default="NEW")
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    evaluations: Mapped[list["EligibilityCheck"]] = relationship(
        "EligibilityCheck",
        back_populates="opportunity",
        cascade="all, delete-orphan",
    )


class EligibilityCheck(Base):
    __tablename__ = "eligibility_checks"
    __table_args__ = (
        Index("ix_eligibility_checks_candidate_eval", "candidate_profile_id", "evaluated_at"),
        Index("ix_eligibility_checks_opportunity", "opportunity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=True,
    )
    resume_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
    )
    candidate_profile_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    qualification_verdict: Mapped[str] = mapped_column(String(200), default="")
    matched_requirements_json: Mapped[str] = mapped_column(Text, default="[]")
    failed_requirements_json: Mapped[str] = mapped_column(Text, default="[]")
    missing_information_json: Mapped[str] = mapped_column(Text, default="[]")
    explanation: Mapped[str] = mapped_column(Text, default="")
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    score_total: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_breakdown_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    suitability_verdict: Mapped[str] = mapped_column(String(64), default="UNSCORED", server_default="UNSCORED")
    is_recommended: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    opportunity: Mapped[Opportunity | None] = relationship("Opportunity", back_populates="evaluations")


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        Index("ix_job_sources_url", "source_url", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), default="company_career")
    allowed_domain: Mapped[str] = mapped_column(String(120), nullable=False)
    access_method: Mapped[str] = mapped_column(String(32), default="html")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    compliance_status: Mapped[str] = mapped_column(String(32), default="PERMITTED")
    min_interval_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_scan_status: Mapped[str] = mapped_column(String(32), default="NEVER_SCANNED")
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )


class JobDiscoveryRun(Base):
    __tablename__ = "job_discovery_runs"
    __table_args__ = (
        Index("ix_job_discovery_runs_started", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("job_sources.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), default="RUNNING")
    jobs_found: Mapped[int] = mapped_column(Integer, default=0)
    new_jobs: Mapped[int] = mapped_column(Integer, default=0)
    updated_jobs: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_jobs: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApplicationStatus(str, Enum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    SUBMITTING = "SUBMITTING"
    SUBMITTED = "SUBMITTED"
    NEEDS_USER_ACTION = "NEEDS_USER_ACTION"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED_BY_EMPLOYER = "REJECTED_BY_EMPLOYER"


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        Index("ix_applications_opportunity_status", "opportunity_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("opportunities.id", ondelete="CASCADE"),
        nullable=False,
    )
    resume_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
    )
    approval_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("approvals.id", ondelete="SET NULL"),
        nullable=True,
    )
    company: Mapped[str] = mapped_column(String(160), nullable=False)
    role_title: Mapped[str] = mapped_column(String(200), nullable=False)
    application_url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(32), default=ApplicationStatus.DRAFT.value)
    tailored_resume_version: Mapped[int] = mapped_column(Integer, default=1)
    tailored_resume_text: Mapped[str] = mapped_column(Text, default="")
    tailored_resume_path: Mapped[str] = mapped_column(String(500), default="")
    cover_letter_version: Mapped[int] = mapped_column(Integer, default=1)
    cover_letter_text: Mapped[str] = mapped_column(Text, default="")
    form_payload_json: Mapped[str] = mapped_column(Text, default="{}")
    missing_fields_json: Mapped[str] = mapped_column(Text, default="[]")
    match_summary_json: Mapped[str] = mapped_column(Text, default="{}")
    snapshot_hash: Mapped[str] = mapped_column(String(64), default="")
    portal_reference_id: Mapped[str] = mapped_column(String(120), default="")
    action_required_reason: Mapped[str] = mapped_column(Text, default="")
    failure_reason: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        onupdate=utcnow,
    )

    events: Mapped[list["ApplicationEvent"]] = relationship(
        "ApplicationEvent",
        back_populates="application",
        cascade="all, delete-orphan",
    )


class ApplicationEvent(Base):
    __tablename__ = "application_events"
    __table_args__ = (
        Index("ix_application_events_app_created", "application_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), default="dashboard")
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    application: Mapped[Application] = relationship("Application", back_populates="events")
