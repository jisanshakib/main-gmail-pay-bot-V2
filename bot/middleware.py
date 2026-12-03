"""Aiogram middleware: maintenance/stop gate, ban-check, rate-limit, auto-register."""

from __future__ import annotations

import html
import logging
import re
import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject, Update

from bot.api_client import api, APIError
from bot.config import settings
from bot.i18n import cache_user_lang, get_user_lang

logger = logging.getLogger(__name__)

_REF_START_RE = re.compile(r"^/start(?:@[A-Za-z0-9_]+)?\s+(?:ref_)?(\d+)\b", re.IGNORECASE)


def parse_referral_payload(text: str | None, self_telegram_id: int | None = None) -> int | None:
    """Extract a valid referrer Telegram ID from `/start ref_<id>` or `/start <id>` deep-link payloads.
    Returns None for missing, malformed, non-positive, or self-referral payloads."""
    if not text:
        return None
    match = _REF_START_RE.match(text.strip())
    if not match:
        return None
    try:
        ref_id = int(match.group(1))
    except (ValueError, TypeError):
        return None
    if ref_id <= 0:
        return None
    if self_telegram_id is not None and ref_id == int(self_telegram_id):
        return None
    return ref_id


def is_bot_stopped_value(raw: Any) -> bool:
    """Return True if the persisted bot_stopped setting indicates maintenance/off state."""
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def format_bot_stopped_message(lang: str, channel_link: str) -> str:
    """Build localized offline/maintenance message with the admin-configured update channel link."""
    link = (channel_link or "").strip()
    safe_link = html.escape(link)
    if lang == "bn":
        if safe_link:
            return (
                "⛔ বট এই মুহূর্তে অফ আছে।\n"
                "সকল ধরনের আপডেট জানার জন্য এই চ্যানেলে জয়েন করুন:\n"
                f"{safe_link}"
            )
        return (
            "⛔ বট এই মুহূর্তে অফ আছে।\n"
            "অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন।"
        )
    if safe_link:
        return (
            "⛔ The bot is currently off.\n"
            "Join this channel for all updates:\n"
            f"{safe_link}"
        )
    return (
        "⛔ The bot is currently off.\n"
        "Please check back later."
    )


class BotMaintenanceMiddleware(BaseMiddleware):
    """Outer middleware that intercepts ALL user interactions when the admin has stopped the bot."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        try:
            # Embedded Render bot gets instant 0ms push invalidation from backend/cache.py;
            # standalone bots use a tight 5s staleness bound to pick up Stop/Start quickly.
            max_age = None if api.is_embedded else 5.0
            cfg = await api.get_settings(max_age=max_age)
        except Exception as exc:
            logger.debug("Maintenance check skipped (settings fetch failed): %s", exc)
            return await handler(event, data)

        # Share already-fetched settings with all downstream handlers on this exact update (0 duplicate calls)
        if isinstance(cfg, dict):
            data["bot_settings"] = cfg

        if not is_bot_stopped_value(cfg.get("bot_stopped")):
            return await handler(event, data)

        tg_id = _get_tg_id(event)
        lang = "en"
        if tg_id is not None:
            try:
                lang = await get_user_lang(tg_id)
            except Exception:
                lang = "en"

        channel_link = (
            str(cfg.get("bot_stop_channel_link") or "").strip()
            or str(cfg.get("news_channel") or "").strip()
        )
        msg_text = format_bot_stopped_message(lang, channel_link)

        if isinstance(event, Message):
            await event.answer(msg_text, parse_mode="HTML")
            return
        if isinstance(event, CallbackQuery):
            alert = "⛔ বট এই মুহূর্তে অফ আছে।" if lang == "bn" else "⛔ The bot is currently off."
            try:
                await event.answer(alert, show_alert=True)
            except Exception:
                pass
            if event.message is not None:
                await event.message.answer(msg_text, parse_mode="HTML")
            return
        return

# ── Ban-check cache (telegram_id → (is_banned, expires_at)) ─────────────────

_MAX_MW_CACHE_SIZE = 10000
_ban_cache: Dict[int, tuple[bool, float]] = {}


def _prune_ttl_dict(store: Dict[int, tuple[Any, float]], now: float) -> None:
    if len(store) < _MAX_MW_CACHE_SIZE:
        return
    expired = [k for k, (_, exp) in store.items() if now >= exp]
    for k in expired:
        store.pop(k, None)
    if len(store) >= _MAX_MW_CACHE_SIZE:
        for k in list(store.keys())[: _MAX_MW_CACHE_SIZE // 5]:
            store.pop(k, None)


def seed_ban_cache(telegram_id: int, is_banned: bool) -> None:
    """Seed per-user ban cache (avoids duplicate user-info lookup right after registration)."""
    now = time.monotonic()
    _prune_ttl_dict(_ban_cache, now)
    _ban_cache[int(telegram_id)] = (bool(is_banned), now + settings.BAN_CACHE_TTL)


def invalidate_ban_cache(telegram_id: int) -> None:
    """Immediately drop cached ban status for *telegram_id* after ban/unban or auto-ban."""
    _ban_cache.pop(int(telegram_id), None)


def _get_tg_id(event: TelegramObject) -> int | None:
    """Extract telegram user id from the event."""
    if isinstance(event, Message) and event.from_user:
        return event.from_user.id
    if isinstance(event, CallbackQuery) and event.from_user:
        return event.from_user.id
    return None


# ── Ban-check middleware ─────────────────────────────────────────────────────


class BanCheckMiddleware(BaseMiddleware):
    """Block banned users from using the bot. Caches results with TTL and warms language cache."""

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
            is_banned = False
            try:
                info = await api.get_user_info(tg_id)
                if isinstance(info, dict):
                    is_banned = bool(info.get("is_banned", False))
                    # Reuse freshly fetched profile within this exact update & warm language cache
                    data["fresh_user_info"] = info
                    if info.get("language"):
                        cache_user_lang(tg_id, info.get("language"))
            except APIError:
                is_banned = False
            except Exception:
                is_banned = False
            _prune_ttl_dict(_ban_cache, now)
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
            # Silently drop spam burst
            if isinstance(event, CallbackQuery):
                await event.answer("⏳ Slow down, please.", show_alert=False)
            return

        if len(_rate_cache) >= _MAX_MW_CACHE_SIZE and tg_id not in _rate_cache:
            cutoff = now - max(60.0, settings.RATE_LIMIT_SECONDS * 10)
            stale = [k for k, ts in _rate_cache.items() if ts < cutoff]
            for k in stale:
                _rate_cache.pop(k, None)
            if len(_rate_cache) >= _MAX_MW_CACHE_SIZE:
                for k in list(_rate_cache.keys())[: _MAX_MW_CACHE_SIZE // 5]:
                    _rate_cache.pop(k, None)

        _rate_cache[tg_id] = now
        return await handler(event, data)


# ── Auto-register middleware ─────────────────────────────────────────────────

_registered: set[int] = set()
_registered_profiles: Dict[int, tuple[str, str]] = {}


def is_user_registered(telegram_id: int) -> bool:
    """Return True if *telegram_id* has already been registered during this bot session."""
    return int(telegram_id) in _registered


def mark_user_registered(telegram_id: int, username: str = "", full_name: str = "") -> None:
    """Record that *telegram_id* is registered along with their last synced profile fields."""
    tid = int(telegram_id)
    if tid not in _registered and len(_registered) >= _MAX_MW_CACHE_SIZE:
        for old_id in list(_registered)[: _MAX_MW_CACHE_SIZE // 5]:
            _registered.discard(old_id)
            _registered_profiles.pop(old_id, None)
    _registered.add(tid)
    _registered_profiles[tid] = (username or "", (full_name or "").strip())


def needs_profile_sync(telegram_id: int, username: str = "", full_name: str = "") -> bool:
    """Return True if user's username or full_name changed since last registration sync."""
    tid = int(telegram_id)
    if tid not in _registered:
        return True
    return _registered_profiles.get(tid) != (username or "", (full_name or "").strip())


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
            full_name: str = ""
            referred_by: int | None = None
            if isinstance(event, (Message, CallbackQuery)) and event.from_user:
                username = event.from_user.username
                full_name = getattr(event.from_user, "full_name", "") or ""
            if isinstance(event, Message):
                referred_by = parse_referral_payload(event.text, tg_id)
            try:
                user_data = await api.register_user(
                    tg_id,
                    username or "",
                    full_name=full_name,
                    referred_by=referred_by,
                )
                mark_user_registered(tg_id, username or "", full_name=full_name)
                if isinstance(user_data, dict):
                    data["registered_user"] = user_data
                    seed_ban_cache(tg_id, bool(user_data.get("is_banned", False)))
                    if user_data.get("language"):
                        cache_user_lang(tg_id, user_data.get("language"))
            except Exception as exc:
                logger.warning("Auto-register failed for %s: %s", tg_id, exc)

        return await handler(event, data)
