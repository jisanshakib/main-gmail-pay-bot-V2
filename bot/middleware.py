"""Aiogram middleware: ban-check, rate-limit, auto-register."""

from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject, Update

from bot.api_client import api, APIError
from bot.config import settings

logger = logging.getLogger(__name__)

# ── Ban-check cache (telegram_id → (is_banned, expires_at)) ─────────────────

_ban_cache: Dict[int, tuple[bool, float]] = {}


def invalidate_ban_cache(telegram_id: int) -> None:
    """Immediately drop cached ban status for *telegram_id* after ban/unban or auto-ban."""
    _ban_cache.pop(telegram_id, None)


def _get_tg_id(event: TelegramObject) -> int | None:
    """Extract telegram user id from the event."""
    if isinstance(event, Message) and event.from_user:
        return event.from_user.id
    if isinstance(event, CallbackQuery) and event.from_user:
        return event.from_user.id
    return None


# ── Ban-check middleware ─────────────────────────────────────────────────────


class BanCheckMiddleware(BaseMiddleware):
    """Block banned users from using the bot. Caches results with TTL."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_id = _get_tg_id(event)
        if tg_id is None:
            return await handler(event, data)

        now = time.monotonic()
        cached = _ban_cache.get(tg_id)
        if cached and cached[1] > now:
            is_banned = cached[0]
        else:
            try:
                is_banned = await api.check_ban(tg_id)
            except Exception:
                is_banned = False
            _ban_cache[tg_id] = (is_banned, now + settings.BAN_CACHE_TTL)

        if is_banned:
            if isinstance(event, Message):
                await event.answer(
                    "🚫 <b>Your account has been banned.</b>\n"
                    "Contact support if you believe this is an error.",
                    parse_mode="HTML",
                )
            elif isinstance(event, CallbackQuery):
                await event.answer("🚫 You are banned.", show_alert=True)
            return  # stop processing

        return await handler(event, data)


# ── Rate-limit middleware ────────────────────────────────────────────────────

_rate_cache: Dict[int, float] = {}


class RateLimitMiddleware(BaseMiddleware):
    """Simple per-user cooldown to prevent spam."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_id = _get_tg_id(event)
        if tg_id is None:
            return await handler(event, data)

        now = time.monotonic()
        last = _rate_cache.get(tg_id, 0.0)
        if now - last < settings.RATE_LIMIT_SECONDS:
            # Silently drop
            if isinstance(event, CallbackQuery):
                await event.answer("⏳ Slow down, please.", show_alert=False)
            return

        _rate_cache[tg_id] = now
        return await handler(event, data)


# ── Auto-register middleware ─────────────────────────────────────────────────

_registered: set[int] = set()


class AutoRegisterMiddleware(BaseMiddleware):
    """Ensure the user is registered in the backend on every interaction."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        tg_id = _get_tg_id(event)
        if tg_id is not None and tg_id not in _registered:
            username: str | None = None
            if isinstance(event, (Message, CallbackQuery)) and event.from_user:
                username = event.from_user.username
            try:
                await api.register_user(tg_id, username or "")
                _registered.add(tg_id)
            except Exception as exc:
                logger.warning("Auto-register failed for %s: %s", tg_id, exc)

        return await handler(event, data)
