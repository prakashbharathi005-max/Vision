"""Standalone APScheduler 3.x runner for VISION (Stage 3.4)."""

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import sys
import time
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.config import BASE_DIR, Settings, get_settings
from app.database import SessionLocal
from app.scheduler.jobs import (
    run_daily_review_job,
    run_job_discovery_job,
    run_morning_briefing_job,
    run_notification_dispatcher_job,
    run_official_scan_job,
    run_weekly_review_job,
)
from app.services.source_init_service import initialize_source_registries


class SchedulerAlreadyRunningError(RuntimeError):
    """Raised when a second scheduler instance tries to acquire the single-instance lock."""


class SchedulerInstanceLock:
    """OS-level single-instance file lock preventing duplicate scheduler processes."""

    def __init__(self, lock_path: str | Path) -> None:
        self.lock_path = Path(lock_path)
        self._fp = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = open(self.lock_path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._fp.close()
            self._fp = None
            raise SchedulerAlreadyRunningError(
                f"Another VISION scheduler instance is already running (lock: {self.lock_path})."
            ) from exc

        self._fp.seek(0)
        self._fp.truncate()
        self._fp.write(str(os.getpid()))
        self._fp.flush()

    def release(self) -> None:
        if self._fp is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fp.close()
            self._fp = None


def configure_scheduler_logging() -> logging.Logger:
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "scheduler.log"

    logger = logging.getLogger("vision.scheduler")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        file_handler = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(fmt)
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
        logger.addHandler(stream_handler)
    return logger


def build_scheduler(
    *,
    settings: Optional[Settings] = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> BackgroundScheduler:
    """Create and configure APScheduler 3.x with Asia/Kolkata timezone and idempotent job IDs."""
    cfg = settings or get_settings()
    tz = ZoneInfo(cfg.timezone or "Asia/Kolkata")
    scheduler = BackgroundScheduler(timezone=tz)

    common_kwargs = {
        "replace_existing": True,
        "coalesce": True,
        "max_instances": 1,
        "misfire_grace_time": 300,
    }

    scheduler.add_job(
        run_notification_dispatcher_job,
        trigger=IntervalTrigger(seconds=cfg.dispatcher_interval_seconds, timezone=tz),
        id="notification_dispatcher",
        kwargs={"session_factory": session_factory},
        **common_kwargs,
    )
    scheduler.add_job(
        run_morning_briefing_job,
        trigger=CronTrigger(hour=cfg.morning_briefing_hour, minute=cfg.morning_briefing_minute, timezone=tz),
        id="morning_briefing",
        kwargs={"session_factory": session_factory},
        **common_kwargs,
    )
    scheduler.add_job(
        run_official_scan_job,
        trigger=CronTrigger(hour=cfg.exam_scan_hour, minute=cfg.exam_scan_minute, timezone=tz),
        id="official_exam_scan",
        kwargs={"session_factory": session_factory},
        **common_kwargs,
    )
    scheduler.add_job(
        run_job_discovery_job,
        trigger=CronTrigger(hour=cfg.job_scan_hour, minute=cfg.job_scan_minute, timezone=tz),
        id="job_discovery_scan",
        kwargs={"session_factory": session_factory},
        **common_kwargs,
    )
    scheduler.add_job(
        run_daily_review_job,
        trigger=CronTrigger(hour=cfg.daily_review_hour, minute=cfg.daily_review_minute, timezone=tz),
        id="daily_review",
        kwargs={"session_factory": session_factory},
        **common_kwargs,
    )
    scheduler.add_job(
        run_weekly_review_job,
        trigger=CronTrigger(
            day_of_week=cfg.weekly_review_day,
            hour=cfg.weekly_review_hour,
            minute=cfg.weekly_review_minute,
            timezone=tz,
        ),
        id="weekly_review",
        kwargs={"session_factory": session_factory},
        **common_kwargs,
    )
    return scheduler


def start_scheduler(
    *,
    settings: Optional[Settings] = None,
    session_factory: Callable[[], Session] = SessionLocal,
    lock_path: Optional[str | Path] = None,
) -> tuple[BackgroundScheduler, SchedulerInstanceLock]:
    cfg = settings or get_settings()
    logger = configure_scheduler_logging()
    lock = SchedulerInstanceLock(lock_path or cfg.scheduler_lock_file)
    lock.acquire()
    try:
        with session_factory() as db:
            initialize_source_registries(db)
        scheduler = build_scheduler(settings=cfg, session_factory=session_factory)
        scheduler.start()
        logger.info("VISION standalone scheduler started (timezone=%s, jobs=%d).", cfg.timezone, len(scheduler.get_jobs()))
        return scheduler, lock
    except Exception:
        lock.release()
        raise


def stop_scheduler(scheduler: BackgroundScheduler, lock: SchedulerInstanceLock) -> None:
    logger = logging.getLogger("vision.scheduler")
    try:
        if scheduler.running:
            scheduler.shutdown(wait=True)
    finally:
        lock.release()
    logger.info("VISION standalone scheduler stopped cleanly.")


def main() -> None:
    scheduler, lock = start_scheduler()
    running = True

    def _handle_signal(_signum, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        while running:
            time.sleep(1)
    finally:
        stop_scheduler(scheduler, lock)


if __name__ == "__main__":
    main()
