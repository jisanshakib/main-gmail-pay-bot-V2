"""Bot configuration — loads settings from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from bot/ directory (or project root)
_env_path = Path(__file__).resolve().parent / ".env"
if _env_path.exists():
    load_dotenv(_env_path)
else:
    load_dotenv()


@dataclass(frozen=True)
class Settings:
    """Immutable application settings populated from environment."""

    # Required
    BOT_TOKEN: str = field(default_factory=lambda: os.environ["BOT_TOKEN"])
    API_BASE_URL: str = field(
        default_factory=lambda: os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
    )

    # Optional — set to enable webhook mode; leave empty for long-polling
    WEBHOOK_URL: str = field(default_factory=lambda: os.getenv("WEBHOOK_URL", ""))

    # Webhook listener (only used when WEBHOOK_URL is set)
    WEBHOOK_HOST: str = field(default_factory=lambda: os.getenv("WEBHOOK_HOST", "0.0.0.0"))
    WEBHOOK_PORT: int = field(
        default_factory=lambda: int(os.getenv("WEBHOOK_PORT", "8443"))
    )

    # Timeouts & limits
    API_TIMEOUT: int = field(
        default_factory=lambda: int(os.getenv("API_TIMEOUT", "15"))
    )
    API_RETRIES: int = field(
        default_factory=lambda: int(os.getenv("API_RETRIES", "2"))
    )
    RATE_LIMIT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("RATE_LIMIT_SECONDS", "1.0"))
    )
    FSM_TIMEOUT_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("FSM_TIMEOUT_SECONDS", "600"))  # 10 min
    )

    # Ban-check cache TTL (seconds)
    BAN_CACHE_TTL: int = field(
        default_factory=lambda: int(os.getenv("BAN_CACHE_TTL", "30"))
    )

    @property
    def use_webhook(self) -> bool:
        return bool(self.WEBHOOK_URL)


settings = Settings()
