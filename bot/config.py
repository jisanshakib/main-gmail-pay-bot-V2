"""Bot configuration — loads all settings from environment variables (Render compatible)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from bot/ directory (or project root) for local dev; Render injects env vars directly
_env_path = Path(__file__).resolve().parent / ".env"
if _env_path.exists():
    load_dotenv(_env_path)
else:
    load_dotenv()


def _default_api_base_url() -> str:
    explicit = os.getenv("API_BASE_URL", "").strip()
    if explicit:
        return explicit
    port = os.getenv("PORT", "8000").strip() or "8000"
    return f"http://127.0.0.1:{port}"


def _default_webhook_url() -> str:
    explicit = os.getenv("WEBHOOK_URL", "").strip()
    if explicit:
        return explicit
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip()
    if render_url:
        return f"{render_url.rstrip('/')}/webhook"
    return ""


@dataclass(frozen=True)
class Settings:
    """Immutable application settings populated from environment variables."""

    # Telegram Bot token (optional at import time when running backend-only)
    BOT_TOKEN: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip())
    API_BASE_URL: str = field(default_factory=_default_api_base_url)

    # Webhook URL (auto-derived from RENDER_EXTERNAL_URL on Render if WEBHOOK_URL is omitted)
    WEBHOOK_URL: str = field(default_factory=_default_webhook_url)
    WEBHOOK_SECRET: str = field(default_factory=lambda: os.getenv("WEBHOOK_SECRET", "").strip())

    # Webhook listener (used when running bot/main.py standalone)
    WEBHOOK_HOST: str = field(default_factory=lambda: os.getenv("WEBHOOK_HOST", "0.0.0.0"))
    WEBHOOK_PORT: int = field(
        default_factory=lambda: int(os.getenv("PORT", os.getenv("WEBHOOK_PORT", "8443")))
    )

    # Timeouts & limits
    API_TIMEOUT: int = field(
        default_factory=lambda: int(os.getenv("API_TIMEOUT", "30"))
    )
    API_RETRIES: int = field(
        default_factory=lambda: int(os.getenv("API_RETRIES", "2"))
    )
    RATE_LIMIT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("RATE_LIMIT_SECONDS", "0.35"))
    )
    FSM_TIMEOUT_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("FSM_TIMEOUT_SECONDS", "600"))
    )
    TASK_EXPIRY_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("TASK_EXPIRY_SECONDS", "600"))
    )

    # Short-TTL cache durations (seconds) for slow-changing config & user preferences
    BAN_CACHE_TTL: int = field(
        default_factory=lambda: int(os.getenv("BAN_CACHE_TTL", "30"))
    )
    SETTINGS_CACHE_TTL: int = field(
        default_factory=lambda: int(os.getenv("SETTINGS_CACHE_TTL", "45"))
    )
    LANG_CACHE_TTL: int = field(
        default_factory=lambda: int(os.getenv("LANG_CACHE_TTL", "60"))
    )

    @property
    def use_webhook(self) -> bool:
        return bool(self.WEBHOOK_URL)


settings = Settings()
