"""Application configuration loaded from environment variables."""

from functools import lru_cache
import os
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


def _default_database_url() -> str:
    """Use ephemeral /tmp storage on Vercel, never the read-only app bundle."""
    if os.getenv("VERCEL"):
        return "sqlite:////tmp/vision.db"
    return f"sqlite:///{(BASE_DIR / 'data' / 'vision.db').as_posix()}"


class Settings(BaseSettings):
    """VISION settings loaded from .env without hardcoding secrets."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VISION"
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"

    database_url: str = _default_database_url()

    ai_provider: str = "gemini"
    gemini_api_key: Optional[str] = Field(default=None)
    gemini_model: str = "gemini-2.5-flash"

    telegram_bot_token: Optional[str] = Field(default=None)
    telegram_allowed_user_id: Optional[str] = Field(default=None)
    vision_api_token: Optional[str] = Field(default=None)

    # Scheduler defaults (Asia/Kolkata)
    morning_briefing_hour: int = 6
    morning_briefing_minute: int = 30
    exam_scan_hour: int = 7
    exam_scan_minute: int = 0
    job_scan_hour: int = 8
    job_scan_minute: int = 0
    daily_review_hour: int = 21
    daily_review_minute: int = 0
    weekly_review_day: str = "sun"
    weekly_review_hour: int = 19
    weekly_review_minute: int = 0
    dispatcher_interval_seconds: int = 60
    scheduler_lock_file: str = str(BASE_DIR / "data" / "vision_scheduler.lock")
    run_telegram_polling: bool = True

    @property
    def is_gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.strip())

    @property
    def is_telegram_configured(self) -> bool:
        return bool(
            self.telegram_bot_token
            and self.telegram_bot_token.strip()
            and self.telegram_allowed_user_id
            and self.telegram_allowed_user_id.strip().isdigit()
        )

    @property
    def allowed_telegram_user_id_int(self) -> Optional[int]:
        if self.is_telegram_configured and self.telegram_allowed_user_id:
            return int(self.telegram_allowed_user_id.strip())
        return None

    @property
    def is_vercel_runtime(self) -> bool:
        return bool(os.getenv("VERCEL"))

    @property
    def database_backend(self) -> str:
        return "postgresql" if self.database_url.startswith(("postgres://", "postgresql://", "postgresql+")) else "sqlite"


@lru_cache
def get_settings() -> Settings:
    return Settings()
