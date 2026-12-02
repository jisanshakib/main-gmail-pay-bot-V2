"""Async HTTP client for the FastAPI backend API."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

import aiohttp

from bot.config import settings

logger = logging.getLogger(__name__)


class APIError(Exception):
    """Raised when the backend returns a non-2xx status."""

    def __init__(self, status: int, detail: str = "", data: Optional[dict] = None):
        self.status = status
        self.detail = detail
        self.data = data or {}
        super().__init__(f"API {status}: {detail}")


class APIClient:
    """Thin async wrapper around the backend bot-facing endpoints."""

    def __init__(self) -> None:
        self._base = settings.API_BASE_URL.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(
            total=settings.API_TIMEOUT,
            connect=5.0,
            sock_connect=5.0,
            sock_read=settings.API_TIMEOUT,
        )
        self._retries = settings.API_RETRIES
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_lock: Optional[asyncio.Lock] = None
        self._session_lock_loop: Optional[asyncio.AbstractEventLoop] = None
        # Embedded mode flag (set True when running inside backend.main:app on Render)
        self.is_embedded: bool = False
        # Short-TTL cache for slow-changing bot_settings (rates, strike_limit, channel/help, min_withdrawal, bot_stopped)
        # Tuple: (settings_dict, fetched_at_monotonic, expires_at_monotonic)
        self._settings_cache: Optional[tuple[dict, float, float]] = None
        self._settings_lock: Optional[asyncio.Lock] = None
        self._settings_lock_loop: Optional[asyncio.AbstractEventLoop] = None

    def set_embedded(self, embedded: bool = True) -> None:
        """Mark whether the bot runs inside the FastAPI process (instant 0ms cache push invalidation)."""
        self.is_embedded = bool(embedded)

    def prime_settings_cache(self, data: dict) -> None:
        """Directly populate bot_settings cache in memory (used by embedded backend on startup/admin save)."""
        if not isinstance(data, dict):
            return
        ttl = max(1, int(getattr(settings, "SETTINGS_CACHE_TTL", 45)))
        now = time.monotonic()
        self._settings_cache = (dict(data), now, now + ttl)

    def invalidate_settings_cache(self) -> None:
        """Immediately drop cached bot_settings (called on admin settings updates)."""
        self._settings_cache = None

    def _get_session_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._session_lock is None or self._session_lock_loop is not loop:
            self._session_lock = asyncio.Lock()
            self._session_lock_loop = loop
        return self._session_lock

    def _get_settings_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._settings_lock is None or self._settings_lock_loop is not loop:
            self._settings_lock = asyncio.Lock()
            self._settings_lock_loop = loop
        return self._settings_lock

    # -- lifecycle ------------------------------------------------------------

    async def start(self) -> None:
        async with self._get_session_lock():
            if self._session is not None and not self._session.closed:
                return
            connector = aiohttp.TCPConnector(
                limit=64,
                limit_per_host=64,
                ttl_dns_cache=300,
                keepalive_timeout=60,
                enable_cleanup_closed=True,
                force_close=False,
            )
            self._session = aiohttp.ClientSession(timeout=self._timeout, connector=connector)

    async def close(self) -> None:
        if self._session is not None:
            if not self._session.closed:
                await self._session.close()
            self._session = None
        self._settings_lock = None
        self._settings_lock_loop = None
        self._session_lock = None
        self._session_lock_loop = None

    # -- internal helpers -----------------------------------------------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Any = None,
        return_headers: bool = False,
        idempotent: Optional[bool] = None,
    ) -> Any:
        """Execute an HTTP request over the pooled session with safe retries for idempotent calls only."""
        if self._session is None or self._session.closed:
            await self.start()

        url = f"{self._base}{path}"
        can_retry = (method.upper() == "GET") if idempotent is None else bool(idempotent)
        max_attempts = (self._retries + 1) if can_retry else 1
        last_exc: Optional[Exception] = None

        for attempt in range(1, max_attempts + 1):
            try:
                async with self._session.request(  # type: ignore[union-attr]
                    method, url, json=json, params=params
                ) as resp:
                    if resp.content_type == "application/json":
                        body = await resp.json()
                    else:
                        raw_text = await resp.text()
                        body = {"detail": raw_text[:240]} if raw_text else {}
                    if resp.status >= 400:
                        raw_detail = body.get("detail", "") if isinstance(body, dict) else str(body)
                        if isinstance(raw_detail, dict):
                            msg = str(raw_detail.get("message") or raw_detail.get("detail") or "")
                            raise APIError(resp.status, msg, data=raw_detail)
                        raise APIError(resp.status, str(raw_detail))
                    if return_headers:
                        return body, dict(resp.headers)
                    return body
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt < max_attempts:
                    await asyncio.sleep(0.2 * attempt)
                    logger.warning("Retry %d for %s %s: %s", attempt, method, path, exc)

        raise last_exc  # type: ignore[misc]

    # -- public API methods ---------------------------------------------------

    async def register_user(self, telegram_id: int, username: str | None, full_name: str | None = None) -> dict:
        """Register or update a user on /start (including Telegram display name)."""
        payload: dict[str, Any] = {
            "telegram_id": telegram_id,
            "username": username or "",
        }
        if full_name:
            payload["full_name"] = full_name.strip()
        return await self._request(
            "POST",
            "/api/bot/register-user",
            json=payload,
            idempotent=True,
        )

    async def get_settings(self, force_refresh: bool = False, max_age: Optional[float] = None) -> dict:
        """Fetch bot_settings with short-TTL caching (default 45s) & lock deduplication.
        Never caches live balances, live strikes, or recent submissions.
        Optional *max_age* (seconds) enforces a tighter staleness bound (e.g. for standalone bot_stopped checks)."""
        now = time.monotonic()
        cached = self._settings_cache
        if not force_refresh and cached is not None:
            data_c, fetched_at, expires_at = cached
            age_ok = True if max_age is None else (now - fetched_at) < max_age
            if now < expires_at and age_ok:
                return dict(data_c)

        async with self._get_settings_lock():
            now = time.monotonic()
            cached = self._settings_cache
            if not force_refresh and cached is not None:
                data_c, fetched_at, expires_at = cached
                age_ok = True if max_age is None else (now - fetched_at) < max_age
                if now < expires_at and age_ok:
                    return dict(data_c)

            data, headers = await self._request("GET", "/api/bot/settings", return_headers=True)
            if isinstance(data, dict):
                ttl = max(1, int(getattr(settings, "SETTINGS_CACHE_TTL", 45)))
                done_at = time.monotonic()
                self._settings_cache = (dict(data), done_at, done_at + ttl)
                # Keep the persistent /start welcome cache automatically in sync with version changes
                try:
                    from bot.welcome_cache import welcome_cache
                    header_ver = (
                        headers.get("X-Welcome-Version")
                        or headers.get("x-welcome-version")
                        or None
                    )
                    welcome_cache.sync_from_settings(data, version=header_ver)
                except Exception:
                    pass
                return dict(data)
            return {}

    async def get_welcome_message(self) -> dict:
        """Fetch persistent `/start` welcome settings + version/ETag from the backend."""
        res = await self._request("GET", "/api/bot/welcome-message")
        return res if isinstance(res, dict) else {}

    async def get_user_info(self, telegram_id: int) -> dict:
        """Get user profile + stats."""
        return await self._request("GET", f"/api/bot/user-info/{telegram_id}")

    async def get_user_submissions(self, telegram_id: int, days: int = 7) -> list[dict]:
        """Get user's Gmail submissions from the last *days* (default 7)."""
        res = await self._request(
            "GET",
            f"/api/bot/user-submissions/{telegram_id}",
            params={"days": days},
        )
        return res if isinstance(res, list) else []

    async def get_user_language(self, telegram_id: int) -> dict:
        """Get a user's saved language preference ('en', 'bn', or None)."""
        return await self._request("GET", f"/api/bot/user-language/{telegram_id}")

    async def set_user_language(self, telegram_id: int, language: str) -> dict:
        """Save a user's language preference ('en' or 'bn') strictly for this user."""
        return await self._request(
            "POST",
            f"/api/bot/user-language/{telegram_id}",
            json={"language": language},
            idempotent=True,
        )

    async def get_balance(self, telegram_id: int) -> dict:
        """Get user balances (main_balance, pending_balance)."""
        return await self._request("GET", f"/api/bot/balance/{telegram_id}")

    async def assign_task(self, telegram_id: int) -> dict:
        """Assign a persistent recovery email + generated Gmail credentials to the user."""
        return await self._request("GET", f"/api/bot/assign-task/{telegram_id}")

    async def submit_account(
        self,
        telegram_id: int,
        submission_type: str,
        email: str,
        password: str,
        recovery_email: str | None = None,
        secret_key_2fa: str | None = None,
        assigned_at: str | None = None,
    ) -> dict:
        """Submit a completed account (normal or 2fa)."""
        payload: dict[str, Any] = {
            "telegram_id": telegram_id,
            "submission_type": submission_type,
            "email": email,
            "password": password,
        }
        if recovery_email:
            payload["recovery_email"] = recovery_email
        if secret_key_2fa:
            payload["secret_key_2fa"] = secret_key_2fa
        if assigned_at:
            payload["assigned_at"] = assigned_at
        return await self._request("POST", "/api/bot/submit", json=payload)

    async def request_withdrawal(
        self,
        telegram_id: int,
        method: str,
        wallet_or_number: str,
        amount: float,
    ) -> dict:
        """Create a withdrawal request."""
        return await self._request(
            "POST",
            "/api/bot/withdraw-request",
            json={
                "telegram_id": telegram_id,
                "method": method,
                "wallet_or_number": wallet_or_number,
                "amount": amount,
            },
        )

    async def check_ban(self, telegram_id: int) -> bool:
        """Return True if the user is banned. Uses user-info endpoint."""
        try:
            info = await self.get_user_info(telegram_id)
            return bool(info.get("is_banned", False))
        except APIError:
            return False


# Module-level singleton
api = APIClient()
