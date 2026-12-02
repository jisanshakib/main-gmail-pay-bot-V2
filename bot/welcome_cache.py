"""
Persistent (zero-expiry) in-memory cache for the localized `/start` welcome message.

- Stores pre-rendered English ("en") and Bangla ("bn") `/start` welcome messages
  along with any embedded dynamic settings/placeholders and optional Telegram banner `file_id`.
- Never expires on a short TTL timer; stays cached permanently in memory until
  explicitly invalidated or refreshed when welcome/bot settings are updated.
- Thread-safe (`threading.RLock`) so FastAPI sync routes running in worker threads
  can immediately invalidate or refresh the cache when the bot runs embedded, while
  async callers deduplicate cold-start fetches safely.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import re
import threading
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional

from bot.i18n import (
    format_rate,
    format_usd_bdt,
    parse_bdt_rate,
    tr,
)

logger = logging.getLogger(__name__)

# Keys that control maintenance/stop state rather than `/start` welcome content.
# Everything else in `bot_settings` is included in the welcome version fingerprint so
# updating any branding, channel, support, description, or embedded placeholder rate
# automatically invalidates and refreshes the cached `/start` welcome message.
_NON_WELCOME_KEYS = frozenset({"bot_stopped", "bot_stop_channel_link"})

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


def _safe_float(raw: Any, default: float) -> float:
    try:
        if raw in (None, ""):
            return default
        return float(raw)
    except (ValueError, TypeError):
        return default


def _safe_int(raw: Any, default: int, minimum: int = 0) -> int:
    try:
        if raw in (None, ""):
            return default
        val = int(float(raw))
        return val if val >= minimum else default
    except (ValueError, TypeError):
        return default


def compute_welcome_version(settings_dict: Optional[Dict[str, Any]]) -> str:
    """Compute a deterministic content version/ETag for `/start`-relevant settings."""
    cfg = settings_dict if isinstance(settings_dict, dict) else {}
    normalized = {
        str(k): ("" if v is None else str(v))
        for k, v in cfg.items()
        if str(k) not in _NON_WELCOME_KEYS
    }
    canonical = json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _render_placeholders(template: str, placeholders: Dict[str, str]) -> str:
    """Safely expand `{key}` placeholders without failing on unknown keys or literal braces."""
    if not template or "{" not in template:
        return template
    return _PLACEHOLDER_RE.sub(lambda m: placeholders.get(m.group(1), m.group(0)), template)


def _build_placeholders(settings_dict: Dict[str, Any]) -> Dict[str, str]:
    """Build dynamic placeholder map from bot settings for optional template variables."""
    bdt_rate = parse_bdt_rate(settings_dict)
    normal_rate = _safe_float(settings_dict.get("normal_rate"), 0.30)
    two_fa_rate = _safe_float(settings_dict.get("two_fa_rate"), 0.50)
    min_wd = _safe_float(settings_dict.get("min_withdrawal"), 5.00)
    ref_bonus = _safe_float(settings_dict.get("ref_bonus"), 0.10)
    strike_limit = _safe_int(settings_dict.get("strike_limit"), 5, minimum=1)
    rate_limit_min = _safe_int(settings_dict.get("submission_rate_limit_minutes"), 7, minimum=0)

    bot_name = str(settings_dict.get("bot_name") or "").strip() or "Gmail Bot"
    channel_link = str(settings_dict.get("news_channel") or settings_dict.get("channel_link") or "").strip()
    raw_support = str(settings_dict.get("support_username") or "").strip()
    support_handle = (
        raw_support
        if (not raw_support or raw_support.startswith(("@", "http://", "https://")))
        else f"@{raw_support}"
    )

    return {
        "bot_name": bot_name,
        "news_channel": channel_link,
        "channel_link": channel_link,
        "support_username": support_handle,
        "normal_rate": f"${normal_rate:.2f}",
        "two_fa_rate": f"${two_fa_rate:.2f}",
        "min_withdrawal": f"${min_wd:.2f}",
        "ref_bonus": f"${ref_bonus:.2f}",
        "usd_to_bdt_rate": format_rate(bdt_rate),
        "normal_reward": format_usd_bdt(normal_rate, bdt_rate),
        "two_fa_reward": format_usd_bdt(two_fa_rate, bdt_rate),
        "min_withdrawal_display": format_usd_bdt(min_wd, bdt_rate),
        "strike_limit": str(strike_limit),
        "submission_rate_limit_minutes": str(rate_limit_min),
    }


@dataclass(frozen=True)
class CachedWelcomeMessage:
    """Immutable rendered `/start` welcome payload for a single language."""

    lang: str
    text: str
    banner_url: str
    version: str
    banner_file_id: Optional[str] = None


def _format_channel_href(raw_link: str) -> str:
    """Normalize @channel handles or URLs into a valid Telegram HTML href."""
    link = (raw_link or "").strip()
    if not link:
        return ""
    if link.startswith(("http://", "https://")):
        return html.escape(link, quote=True)
    if link.startswith("@"):
        return html.escape(f"https://t.me/{link.lstrip('@')}", quote=True)
    if link.startswith("t.me/"):
        return html.escape(f"https://{link}", quote=True)
    return html.escape(f"https://t.me/{link}", quote=True)


def build_welcome_message(
    lang: str,
    settings_dict: Optional[Dict[str, Any]],
    *,
    version: Optional[str] = None,
    banner_file_id: Optional[str] = None,
) -> CachedWelcomeMessage:
    """Build the localized `/start` welcome message HTML & banner metadata from settings."""
    norm_lang = "bn" if str(lang or "").strip().lower() == "bn" else "en"
    s = settings_dict if isinstance(settings_dict, dict) else {}
    ver = version or compute_welcome_version(s)
    placeholders = _build_placeholders(s)

    bot_name = html.escape(str(s.get("bot_name") or "").strip() or "Gmail Bot")

    # Optional per-language welcome overrides (if configured via API), falling back to bot_description
    raw_description = (
        s.get(f"welcome_message_{norm_lang}")
        or s.get("welcome_message")
        or s.get("bot_description")
        or ""
    )
    raw_description = str(raw_description).strip()
    if raw_description:
        description = _render_placeholders(raw_description, placeholders)
    else:
        description = tr(
            norm_lang,
            "Welcome! Complete Gmail tasks and earn rewards. 💰",
            "স্বাগতম! জিমেইল কাজ সম্পন্ন করুন এবং আয় করুন। 💰",
        )

    channel_link = str(s.get("news_channel") or s.get("channel_link") or "").strip()
    support_user = str(s.get("support_username") or "").strip()
    banner_url = str(s.get("banner_image_url") or "").strip()
    news_raw = str(s.get("news") or "").strip()
    news = _render_placeholders(news_raw, placeholders) if news_raw else ""

    lines = [
        tr(norm_lang, f"<b>👋 Welcome to {bot_name}!</b>\n", f"<b>👋 {bot_name}-এ স্বাগতম!</b>\n")
    ]
    if description:
        lines.append(f"{description}\n")
    if news:
        lines.append(
            tr(norm_lang, f"📰 <b>Latest News:</b> {news}\n", f"📰 <b>সর্বশেষ খবর:</b> {news}\n")
        )
    if channel_link:
        safe_href = _format_channel_href(channel_link)
        lines.append(
            tr(
                norm_lang,
                f'📢 <b>Join our channel:</b> <a href="{safe_href}">Click Here</a>\n',
                f'📢 <b>আমাদের চ্যানেলে যোগ দিন:</b> <a href="{safe_href}">এখানে ক্লিক করুন</a>\n',
            )
        )
    if support_user:
        handle = support_user if support_user.startswith(("@", "http://", "https://")) else f"@{support_user}"
        safe_handle = html.escape(handle)
        lines.append(
            tr(norm_lang, f"🛟 <b>Support:</b> {safe_handle}\n", f"🛟 <b>সাপোর্ট:</b> {safe_handle}\n")
        )
    lines.append(
        tr(norm_lang, "Use the menu below to get started. ⬇️", "শুরু করতে নিচের মেনু ব্যবহার করুন। ⬇️")
    )

    text = "\n".join(lines)
    return CachedWelcomeMessage(
        lang=norm_lang,
        text=text,
        banner_url=banner_url,
        version=ver,
        banner_file_id=banner_file_id if banner_url else None,
    )


class WelcomeMessageCache:
    """
    Zero-expiry persistent in-memory cache for `/start` welcome messages (EN & BN).

    Once populated, entries stay cached indefinitely until `invalidate()` or
    `update_from_settings()` / `sync_from_settings()` detects an update.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._messages: Dict[str, CachedWelcomeMessage] = {}
        self._settings: Optional[Dict[str, str]] = None
        self._version: Optional[str] = None
        self._banner_url: str = ""
        self._banner_file_id: Optional[str] = None
        self._async_lock: Optional[asyncio.Lock] = None
        self._async_lock_loop: Optional[asyncio.AbstractEventLoop] = None

    def _get_async_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._async_lock is None or self._async_lock_loop is not loop:
            self._async_lock = asyncio.Lock()
            self._async_lock_loop = loop
        return self._async_lock

    @property
    def is_populated(self) -> bool:
        with self._lock:
            return bool(self._messages) and self._version is not None

    @property
    def version(self) -> Optional[str]:
        with self._lock:
            return self._version

    def get(self, lang: str) -> Optional[CachedWelcomeMessage]:
        """Return cached `/start` welcome message immediately (zero-expiry) or None if cold."""
        norm_lang = "bn" if str(lang or "").strip().lower() == "bn" else "en"
        with self._lock:
            return self._messages.get(norm_lang)

    def update_from_settings(
        self,
        settings_dict: Dict[str, Any],
        *,
        version: Optional[str] = None,
    ) -> str:
        """Build and persistently cache both English and Bangla `/start` welcome messages."""
        cfg = {str(k): ("" if v is None else str(v)) for k, v in (settings_dict or {}).items()}
        new_version = (version or "").strip() or compute_welcome_version(cfg)
        new_banner_url = cfg.get("banner_image_url", "").strip()

        with self._lock:
            # Preserve cached Telegram banner file_id only if banner_image_url did not change
            keep_file_id = self._banner_file_id if (new_banner_url and new_banner_url == self._banner_url) else None
            self._settings = cfg
            self._version = new_version
            self._banner_url = new_banner_url
            self._banner_file_id = keep_file_id
            self._messages = {
                "en": build_welcome_message("en", cfg, version=new_version, banner_file_id=keep_file_id),
                "bn": build_welcome_message("bn", cfg, version=new_version, banner_file_id=keep_file_id),
            }
        logger.debug("Persistent /start welcome cache populated (version=%s)", new_version)
        return new_version

    def sync_from_settings(
        self,
        settings_dict: Dict[str, Any],
        *,
        version: Optional[str] = None,
    ) -> bool:
        """
        Synchronize cache if cold or if the incoming version differs from the cached version.
        Returns True if the cache was updated/refreshed, False if already up to date.
        """
        cfg = settings_dict if isinstance(settings_dict, dict) else {}
        incoming_version = (version or "").strip() or compute_welcome_version(cfg)
        with self._lock:
            if self._messages and self._version == incoming_version:
                return False
        self.update_from_settings(cfg, version=incoming_version)
        return True

    def set_banner_file_id(self, banner_url: str, version: str, file_id: str) -> None:
        """Remember Telegram's cached photo file_id for instant banner delivery until URL changes."""
        url_clean = (banner_url or "").strip()
        fid_clean = (file_id or "").strip()
        if not url_clean or not fid_clean:
            return
        with self._lock:
            if self._version != version or self._banner_url != url_clean:
                return
            if self._banner_file_id == fid_clean:
                return
            self._banner_file_id = fid_clean
            for lang_key, entry in list(self._messages.items()):
                self._messages[lang_key] = CachedWelcomeMessage(
                    lang=entry.lang,
                    text=entry.text,
                    banner_url=entry.banner_url,
                    version=entry.version,
                    banner_file_id=fid_clean,
                )

    def clear_banner_file_id(self, banner_url: str, version: str) -> None:
        """Drop cached Telegram banner file_id if Telegram rejects it (triggers URL fallback)."""
        with self._lock:
            if self._version != version or self._banner_url != (banner_url or "").strip():
                return
            self._banner_file_id = None
            for lang_key, entry in list(self._messages.items()):
                self._messages[lang_key] = CachedWelcomeMessage(
                    lang=entry.lang,
                    text=entry.text,
                    banner_url=entry.banner_url,
                    version=entry.version,
                    banner_file_id=None,
                )

    def invalidate(self) -> None:
        """Immediately invalidate the cached `/start` welcome messages (all languages)."""
        with self._lock:
            self._messages.clear()
            self._settings = None
            self._version = None
            self._banner_url = ""
            self._banner_file_id = None
        logger.info("Persistent /start welcome cache invalidated.")

    async def get_or_load(
        self,
        lang: str,
        fetcher: Callable[[], Awaitable[Dict[str, Any]]],
    ) -> CachedWelcomeMessage:
        """
        Return the cached `/start` welcome message immediately if present.
        On cold start or right after invalidation, fetch once under an async lock,
        cache permanently for both EN and BN, and return.
        """
        cached = self.get(lang)
        if cached is not None:
            return cached

        async with self._get_async_lock():
            cached = self.get(lang)
            if cached is not None:
                return cached

            try:
                payload = await fetcher()
            except Exception as exc:
                logger.warning("Failed to fetch /start welcome settings; using fallback without caching: %s", exc)
                return build_welcome_message(lang, {})

            if isinstance(payload, dict) and isinstance(payload.get("settings"), dict):
                settings_dict = payload["settings"]
                ver = str(payload.get("version") or "").strip() or None
            elif isinstance(payload, dict):
                settings_dict = payload
                ver = None
            else:
                settings_dict = {}
                ver = None

            self.update_from_settings(settings_dict, version=ver)
            loaded = self.get(lang)
            return loaded if loaded is not None else build_welcome_message(lang, settings_dict, version=ver)

    async def preload(self, fetcher: Callable[[], Awaitable[Dict[str, Any]]]) -> bool:
        """Pre-warm the persistent `/start` welcome cache on bot startup."""
        try:
            async with self._get_async_lock():
                payload = await fetcher()
                if isinstance(payload, dict) and isinstance(payload.get("settings"), dict):
                    self.update_from_settings(payload["settings"], version=payload.get("version"))
                elif isinstance(payload, dict):
                    self.update_from_settings(payload)
                else:
                    return False
                return True
        except Exception as exc:
            logger.warning("Welcome cache startup preload skipped: %s", exc)
            return False


# Module-level singleton shared across handlers, API client, and embedded backend hooks
welcome_cache = WelcomeMessageCache()
