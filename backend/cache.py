"""
Thread-safe in-memory caches for backend configuration, persistent `/start` welcome content,
and per-user read views.
- Persistent `/start` welcome cache (ZERO-EXPIRY): holds welcome message settings + content
  version/ETag permanently in memory until explicitly invalidated/refreshed on settings update.
- Config cache (45s TTL): bot_settings (usd_to_bdt_rate, strike_limit, min_withdrawal, rates, channel/help).
- Language cache (60s TTL): per-user language preference ('en'/'bn').
- Profile & 7-day submission history caches (15s TTL): per-user read-only summaries, immediately
  invalidated on every submission, withdrawal, approval, rejection, strike, ban, or balance change.
- NEVER used for task assignment/locking, live financial/withdrawal validation, or live balance checks.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import threading
import time
import urllib.request
from typing import Any, Optional

logger = logging.getLogger(__name__)
_MISSING = object()
_NON_WELCOME_KEYS = frozenset({"bot_stopped", "bot_stop_channel_link"})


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

# Persistent (zero-expiry) welcome payload cache: stays in memory until settings change
_welcome_lock = threading.RLock()
_welcome_payload: Optional[dict[str, Any]] = None


def compute_welcome_version(settings_dict: Optional[dict[str, Any]]) -> str:
    """Deterministic SHA-256 version/ETag for all `/start`-relevant settings."""
    cfg = settings_dict if isinstance(settings_dict, dict) else {}
    normalized = {
        str(k): ("" if v is None else str(v))
        for k, v in cfg.items()
        if str(k) not in _NON_WELCOME_KEYS
    }
    canonical = json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _extract_welcome_settings(settings_dict: Optional[dict[str, Any]]) -> dict[str, str]:
    cfg = settings_dict if isinstance(settings_dict, dict) else {}
    return {
        str(k): ("" if v is None else str(v))
        for k, v in cfg.items()
        if str(k) not in _NON_WELCOME_KEYS
    }


def get_persistent_welcome_payload() -> Optional[dict[str, Any]]:
    """Return persistent zero-expiry welcome payload `{'version': ..., 'settings': {...}}` or None."""
    with _welcome_lock:
        if _welcome_payload is None:
            return None
        return {
            "version": _welcome_payload["version"],
            "settings": dict(_welcome_payload["settings"]),
        }


def set_persistent_welcome_payload(settings_dict: dict[str, Any]) -> dict[str, Any]:
    """Store welcome settings permanently in memory (zero TTL expiry) with computed version."""
    welcome_settings = _extract_welcome_settings(settings_dict)
    version = compute_welcome_version(welcome_settings)
    payload = {"version": version, "settings": welcome_settings}
    with _welcome_lock:
        global _welcome_payload
        _welcome_payload = payload
    return {"version": version, "settings": dict(welcome_settings)}


def invalidate_welcome_cache() -> None:
    """Drop backend persistent welcome cache and embedded bot `/start` welcome cache."""
    global _welcome_payload
    with _welcome_lock:
        _welcome_payload = None
    try:
        from bot.welcome_cache import welcome_cache
        welcome_cache.invalidate()
    except Exception:
        pass


def refresh_settings_and_welcome_cache(fresh_settings: dict[str, str]) -> str:
    """
    Immediately refresh backend settings cache, backend persistent welcome cache,
    and the embedded Telegram bot's persistent `/start` welcome cache after an admin update.
    Returns the new welcome version/ETag.
    """
    normalized = {str(k): ("" if v is None else str(v)) for k, v in (fresh_settings or {}).items()}
    normalized.setdefault("bot_stopped", "false")
    normalized.setdefault("bot_stop_channel_link", "")

    set_cached_settings(normalized)
    payload = set_persistent_welcome_payload(normalized)
    version = payload["version"]

    try:
        from bot.api_client import api as bot_api
        bot_api.prime_settings_cache(normalized)
    except Exception:
        pass

    try:
        from bot.welcome_cache import welcome_cache
        welcome_cache.update_from_settings(payload["settings"], version=version)
    except Exception:
        pass

    return version


def notify_external_bot_welcome_invalidation(version: Optional[str] = None) -> None:
    """
    Optional push invalidation hook for standalone bot deployments when
    `BOT_CACHE_INVALIDATE_URL` is configured (best-effort, non-fatal).
    """
    url = os.getenv("BOT_CACHE_INVALIDATE_URL", "").strip()
    if not url:
        return
    try:
        body = json.dumps({"event": "welcome_cache_invalidate", "version": version or ""}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        secret = os.getenv("WEBHOOK_SECRET", "").strip()
        if secret:
            headers["X-Telegram-Bot-Api-Secret-Token"] = secret
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3.0):
            pass
    except Exception as exc:
        logger.debug("External bot welcome cache push skipped (%s): %s", url, exc)


def get_cached_settings() -> Optional[dict[str, str]]:
    val = settings_cache.get(_SETTINGS_KEY, _MISSING)
    return dict(val) if isinstance(val, dict) else None


def set_cached_settings(data: dict[str, str]) -> None:
    settings_cache.set(_SETTINGS_KEY, dict(data))


def invalidate_settings_cache(invalidate_welcome: bool = True) -> None:
    """Immediately drop backend + embedded bot settings cache after any admin settings change."""
    settings_cache.clear()
    try:
        from bot.api_client import api as bot_api
        bot_api.invalidate_settings_cache()
    except Exception:
        pass
    if invalidate_welcome:
        invalidate_welcome_cache()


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
