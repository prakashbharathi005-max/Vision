"""Telegram bot integration using the shared FastAPI/SQLAlchemy backend."""

import logging
from typing import Optional

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.agents.orchestrator import VisionOrchestrator
from app.config import get_settings
from app.database import SessionLocal
from app.models.core import Approval, ApprovalStatus, Task, TaskStatus
from app.services.profile_service import get_or_create_profile

logger = logging.getLogger("vision.telegram")
orchestrator = VisionOrchestrator()


def is_authorized_user(user_id: Optional[int]) -> bool:
    """Only allow the explicitly configured Telegram User ID."""
    settings = get_settings()
    allowed_id = settings.allowed_telegram_user_id_int
    if allowed_id is None or user_id is None:
        return False
    return user_id == allowed_id


async def _guard(update: Update) -> bool:
    user = update.effective_user
    if not is_authorized_user(user.id if user else None):
        if update.effective_message:
            await update.effective_message.reply_text(
                "Unauthorized access blocked. This VISION bot is private."
            )
        return False
    return True


async def cmd_start(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await update.effective_message.reply_text(
        "VISION Core v0.1 connected.\n"
        "Commands: /help, /profile, /tasks, /today, /approvals, /settings\n"
        "Or send any natural-language message."
    )


async def cmd_help(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    await update.effective_message.reply_text(
        "VISION Bot Commands (Phase 1):\n"
        "/profile - View current profile & primary exam\n"
        "/tasks - List pending tasks\n"
        "/today - Today's 4-hour exam study split & tasks\n"
        "/approvals - View pending approval requests\n"
        "/settings - View integration status"
    )


async def cmd_profile(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    with SessionLocal() as db:
        p = get_or_create_profile(db)
        await update.effective_message.reply_text(
            f"Name: {p.full_name}\n"
            f"Education: {p.education}\n"
            f"Status: {p.current_status}\n"
            f"Primary Exam: {p.primary_exam}\n"
            f"Study Time: {p.daily_exam_study_hours} hrs/day"
        )


async def cmd_tasks(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    with SessionLocal() as db:
        tasks = (
            db.query(Task)
            .filter(Task.status.in_([TaskStatus.PENDING.value, TaskStatus.IN_PROGRESS.value]))
            .order_by(Task.created_at.desc())
            .limit(10)
            .all()
        )
        if not tasks:
            await update.effective_message.reply_text("No pending tasks.")
            return
        lines = [f"- [{t.priority}] {t.title} ({t.status})" for t in tasks]
        await update.effective_message.reply_text("Pending Tasks:\n" + "\n".join(lines))


async def cmd_today(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    with SessionLocal() as db:
        p = get_or_create_profile(db)
        await update.effective_message.reply_text(
            f"Primary Exam: {p.primary_exam}\n"
            "4-Hour Daily Study Split:\n"
            "- 90m: New concepts\n"
            "- 60m: Problem solving & PYQs\n"
            "- 30m: Revision\n"
            "- 45m: Tests & mock practice\n"
            "- 15m: Error analysis"
        )


async def cmd_approvals(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    with SessionLocal() as db:
        pending = (
            db.query(Approval)
            .filter(Approval.status == ApprovalStatus.PENDING_APPROVAL.value)
            .order_by(Approval.created_at.desc())
            .limit(10)
            .all()
        )
        if not pending:
            await update.effective_message.reply_text("No pending approvals.")
            return
        lines = [f"#{a.id}: {a.summary} ({a.action_type} -> {a.target})" for a in pending]
        await update.effective_message.reply_text(
            "Pending Approvals (review in Dashboard):\n" + "\n".join(lines)
        )


async def cmd_settings(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    settings = get_settings()
    ai_mode = f"Gemini ({settings.gemini_model})" if settings.is_gemini_configured else "Safe Fallback"
    await update.effective_message.reply_text(
        f"Timezone: {settings.timezone}\nAI Mode: {ai_mode}\nTelegram: Enabled (Restricted)"
    )


async def handle_text(update: Update, _context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _guard(update):
        return
    text = (update.effective_message.text or "").strip()
    if not text:
        return
    with SessionLocal() as db:
        res = orchestrator.handle_message(db, text, channel="telegram")
        await update.effective_message.reply_text(res.reply)


def build_telegram_application() -> Optional[Application]:
    """Return a configured Telegram Application, or None when safely disabled."""
    settings = get_settings()
    if not settings.is_telegram_configured:
        logger.info("Telegram bot is safely disabled (token or allowed user ID not configured).")
        return None

    app = Application.builder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("profile", cmd_profile))
    app.add_handler(CommandHandler("tasks", cmd_tasks))
    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("approvals", cmd_approvals))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    return app
