"""
Thread-safe short-TTL in-memory cache for backend configuration and per-user read views.
- Config cache (45s TTL): bot_settings (usd_to_bdt_rate, strike_limit, min_withdrawal, rates, channel/help).
- Language cache (60s TTL): per-user language preference ('en'/'bn').
- Profile & 7-day submission history caches (15s TTL): per-user read-only summaries, immediately
  invalidated on every submission, withdrawal, approval, rejection, strike, ban, or balance change.
- NEVER used for task assignment/locking, live financial/withdrawal validation, or live balance checks.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from typing import Any, Optional

_MISSING = object()


class ShortTTLCache:
    """Simple thread-safe TTL cache using monotonic clock."""

    def __init__(self, default_ttl: float = 45.0, max_size: int = 4096) -> None:
        self.default_ttl = float(default_ttl)
        self.max_size = int(max_size)
        self._lock = threading.RLock()
        self._store: dict[Any, tuple[Any, float]] = {}

    def get(self, key: Any, default: Any = _MISSING) -> Any:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return default
            val, expires_at = entry
            if now >= expires_at:
                self._store.pop(key, None)
                return default
            return val

    def set(self, key: Any, value: Any, ttl: Optional[float] = None) -> None:
        duration = self.default_ttl if ttl is None else float(ttl)
        expires_at = time.monotonic() + max(0.0, duration)
        with self._lock:
            if len(self._store) >= self.max_size and key not in self._store:
                self._evict_expired_locked()
                if len(self._store) >= self.max_size:
                    oldest_key = next(iter(self._store))
                    self._store.pop(oldest_key, None)
            self._store[key] = (value, expires_at)

    def invalidate(self, key: Any) -> None:
        with self._lock:
            self._store.pop(key, None)

    def invalidate_where(self, predicate) -> None:
        with self._lock:
            to_drop = [k for k in self._store if predicate(k)]
            for k in to_drop:
                self._store.pop(k, None)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def _evict_expired_locked(self) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._store.items() if now >= exp]
        for k in expired:
            self._store.pop(k, None)


SETTINGS_TTL = float(os.getenv("SETTINGS_CACHE_TTL", "45"))
LANG_TTL = float(os.getenv("LANG_CACHE_TTL", "60"))
PROFILE_TTL = float(os.getenv("PROFILE_CACHE_TTL", "15"))
SUBMISSIONS_TTL = float(os.getenv("SUBMISSIONS_CACHE_TTL", "15"))

settings_cache = ShortTTLCache(default_ttl=SETTINGS_TTL, max_size=16)
user_lang_cache = ShortTTLCache(default_ttl=LANG_TTL, max_size=10000)
user_profile_cache = ShortTTLCache(default_ttl=PROFILE_TTL, max_size=10000)
user_submissions_cache = ShortTTLCache(default_ttl=SUBMISSIONS_TTL, max_size=10000)

_SETTINGS_KEY = "bot_settings_all"


def get_cached_settings() -> Optional[dict[str, str]]:
    val = settings_cache.get(_SETTINGS_KEY, _MISSING)
    return dict(val) if isinstance(val, dict) else None


def set_cached_settings(data: dict[str, str]) -> None:
    settings_cache.set(_SETTINGS_KEY, dict(data))


def invalidate_settings_cache() -> None:
    """Immediately drop backend + embedded bot settings cache after any admin settings change."""
    settings_cache.clear()
    try:
        from bot.api_client import api as bot_api
        bot_api.invalidate_settings_cache()
    except Exception:
        pass


def get_cached_user_lang(telegram_id: int) -> Any:
    """Return cached language ('en', 'bn', or None if cached as unset), or _MISSING on cache miss."""
    return user_lang_cache.get(int(telegram_id), _MISSING)


def set_cached_user_lang(telegram_id: int, language: Optional[str]) -> None:
    user_lang_cache.set(int(telegram_id), language)


def invalidate_user_lang_cache(telegram_id: int) -> None:
    """Immediately drop backend + embedded bot language cache for *telegram_id*."""
    tid = int(telegram_id)
    user_lang_cache.invalidate(tid)
    try:
        from bot.i18n import invalidate_user_lang
        invalidate_user_lang(tid)
    except Exception:
        pass


def get_cached_user_profile(telegram_id: int) -> Optional[dict]:
    val = user_profile_cache.get(int(telegram_id), _MISSING)
    return copy.deepcopy(val) if isinstance(val, dict) else None


def set_cached_user_profile(telegram_id: int, profile_data: dict) -> None:
    user_profile_cache.set(int(telegram_id), copy.deepcopy(profile_data))


def get_cached_user_submissions(telegram_id: int, days: int = 7) -> Optional[list[dict]]:
    val = user_submissions_cache.get((int(telegram_id), int(days)), _MISSING)
    return copy.deepcopy(val) if isinstance(val, list) else None


def set_cached_user_submissions(telegram_id: int, days: int, items: list[dict]) -> None:
    user_submissions_cache.set((int(telegram_id), int(days)), copy.deepcopy(items))


def invalidate_user_cache(telegram_id: int) -> None:
    """Immediately drop per-user profile and 7-day submission caches after any user/admin mutation."""
    tid = int(telegram_id)
    user_profile_cache.invalidate(tid)
    user_submissions_cache.invalidate_where(lambda k: isinstance(k, tuple) and len(k) >= 1 and k[0] == tid)
