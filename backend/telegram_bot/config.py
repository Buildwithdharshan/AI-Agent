"""Environment-driven configuration for the standalone NexoraAI Telegram bot.

Reads strictly from environment variables / `.env` files. Never hardcodes tokens
and masks secrets in string representations so they can never leak into logs.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BOT_DIR.parent
PROJECT_ROOT = BACKEND_DIR.parent


class TelegramBotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    telegram_enabled: bool = False
    telegram_bot_token: SecretStr = SecretStr("")
    telegram_bot_username: str = "NexoraOneaibot"
    telegram_bridge_secret: SecretStr = SecretStr("")
    nexoraai_api_base_url: str = "http://127.0.0.1:8000"
    nexoraai_frontend_url: str = ""
    telegram_api_timeout_seconds: float = Field(default=130.0, ge=5.0, le=300.0)
    telegram_max_message_length: int = Field(default=4000, ge=100, le=8000)
    telegram_rate_limit_seconds: float = Field(default=1.5, ge=0.0, le=30.0)
    log_level: str = "INFO"

    @property
    def api_base_url(self) -> str:
        return (self.nexoraai_api_base_url or "http://127.0.0.1:8000").rstrip("/")

    @property
    def safe_frontend_url(self) -> str | None:
        """Return frontend URL only if it is a valid http(s) URL (for Telegram inline button)."""
        raw = (self.nexoraai_frontend_url or "").strip()
        if not raw:
            return None
        parsed = urlparse(raw)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            # Telegram rejects localhost/127.0.0.1 URLs inside InlineKeyboardButton.url
            host = (parsed.hostname or "").lower()
            if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1"):
                return None
            return raw
        return None

    @property
    def bot_token_value(self) -> str:
        return self.telegram_bot_token.get_secret_value().strip()

    @property
    def bridge_secret_value(self) -> str:
        return self.telegram_bridge_secret.get_secret_value().strip()


@lru_cache(maxsize=1)
def get_bot_settings() -> TelegramBotSettings:
    return TelegramBotSettings()
