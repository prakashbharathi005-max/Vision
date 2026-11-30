"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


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

    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'vision.db').as_posix()}"

    ai_provider: str = "gemini"
    gemini_api_key: Optional[str] = Field(default=None)
    gemini_model: str = "gemini-2.5-flash"

    telegram_bot_token: Optional[str] = Field(default=None)
    telegram_allowed_user_id: Optional[str] = Field(default=None)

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
