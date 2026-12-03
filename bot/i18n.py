"""
Per-user internationalization (English & Bangla) and USD-to-BDT formatting helpers.
Language preference is strictly scoped per Telegram user (stored in Supabase users.language)
so changing one user's language NEVER affects any other user.
"""

from __future__ import annotations

import time
from typing import Dict, Optional

from bot.api_client import api
from bot.config import settings

DEFAULT_USD_TO_BDT_RATE = 125.0

# Strictly per-user short-TTL in-memory cache: telegram_id -> ("en" | "bn", expires_at)
_user_lang_cache: Dict[int, tuple[str, float]] = {}
# Persistent remembered language for returning `/start` users (updated immediately on set_user_lang / invalidate)
_known_user_lang: Dict[int, str] = {}
_MAX_LANG_CACHE_SIZE = 10000


def _prune_lang_caches(now: float) -> None:
    if len(_user_lang_cache) >= _MAX_LANG_CACHE_SIZE:
        expired = [k for k, (_, exp) in _user_lang_cache.items() if now >= exp]
        for k in expired:
            _user_lang_cache.pop(k, None)
        if len(_user_lang_cache) >= _MAX_LANG_CACHE_SIZE:
            for k in list(_user_lang_cache.keys())[: _MAX_LANG_CACHE_SIZE // 5]:
                _user_lang_cache.pop(k, None)
    if len(_known_user_lang) >= _MAX_LANG_CACHE_SIZE:
        for k in list(_known_user_lang.keys())[: _MAX_LANG_CACHE_SIZE // 5]:
            _known_user_lang.pop(k, None)


def _lang_ttl() -> float:
    return float(max(1, int(getattr(settings, "LANG_CACHE_TTL", 60))))


def normalize_lang(lang: Optional[str]) -> Optional[str]:
    if not lang:
        return None
    val = str(lang).strip().lower()
    return val if val in ("en", "bn") else None


def cache_user_lang(telegram_id: int, lang: Optional[str]) -> Optional[str]:
    norm = normalize_lang(lang)
    if norm:
        tid = int(telegram_id)
        now = time.monotonic()
        if tid not in _user_lang_cache and len(_user_lang_cache) >= _MAX_LANG_CACHE_SIZE:
            _prune_lang_caches(now)
        _user_lang_cache[tid] = (norm, now + _lang_ttl())
        _known_user_lang[tid] = norm
    return norm


def invalidate_user_lang(telegram_id: int) -> None:
    """Immediately drop cached language preference for *telegram_id*."""
    tid = int(telegram_id)
    _user_lang_cache.pop(tid, None)
    _known_user_lang.pop(tid, None)


def get_known_user_lang(telegram_id: int) -> Optional[str]:
    """Return remembered language ('en' or 'bn') for instant returning-user `/start`, or None."""
    return _known_user_lang.get(int(telegram_id))


def get_cached_lang(telegram_id: int) -> Optional[str]:
    entry = _user_lang_cache.get(telegram_id)
    if entry is None:
        return None
    lang, expires_at = entry
    if time.monotonic() >= expires_at:
        _user_lang_cache.pop(telegram_id, None)
        return None
    return lang


async def get_user_lang_raw(telegram_id: int) -> Optional[str]:
    """Return user's chosen language ('en' or 'bn'), or None if they have not chosen yet."""
    cached = get_cached_lang(telegram_id)
    if cached:
        return cached
    try:
        res = await api.get_user_language(telegram_id)
        norm = normalize_lang(res.get("language") if isinstance(res, dict) else None)
        if norm:
            cache_user_lang(telegram_id, norm)
        return norm
    except Exception:
        return None


async def get_user_lang(telegram_id: int) -> str:
    """Return user's active language ('en' or 'bn'), defaulting to 'en' if unset."""
    return (await get_user_lang_raw(telegram_id)) or "en"


async def set_user_lang(telegram_id: int, lang: str) -> str:
    """Persist language strictly for *telegram_id* in backend DB and refresh short-TTL cache immediately."""
    norm = normalize_lang(lang) or "en"
    await api.set_user_language(telegram_id, norm)
    invalidate_user_lang(telegram_id)
    cache_user_lang(telegram_id, norm)
    return norm


# ── USD / BDT formatting helpers ─────────────────────────────────────────────

def parse_bdt_rate(settings_dict: dict | None, default: float = DEFAULT_USD_TO_BDT_RATE) -> float:
    if not isinstance(settings_dict, dict):
        return default
    raw = settings_dict.get("usd_to_bdt_rate")
    try:
        val = float(raw)
        return val if val > 0 else default
    except (ValueError, TypeError):
        return default


def _fmt_taka_number(amount: float) -> str:
    """Format Taka cleanly: whole numbers as ৳250, fractional as ৳250.50."""
    rounded = round(float(amount), 2)
    if abs(rounded - round(rounded)) < 0.005:
        return f"৳{int(round(rounded)):,}"
    return f"৳{rounded:,.2f}"


def format_rate(rate: float) -> str:
    return _fmt_taka_number(rate)


def format_bdt(usd_amount: float, rate: float) -> str:
    return _fmt_taka_number(float(usd_amount) * float(rate))


def format_usd(usd_amount: float | int | None) -> str:
    val = 0.0 if usd_amount is None else float(usd_amount)
    return f"${val:,.2f}"


def format_usd_bdt(usd_amount: float | int | None, rate: float) -> str:
    val = 0.0 if usd_amount is None else float(usd_amount)
    return f"${val:,.2f} ({format_bdt(val, rate)})"


# ── Localized Reply Keyboard Labels & Matching Sets ──────────────────────────

MENU_LABELS = {
    "en": {
        "get_task": "📋 Get Task",
        "balance":  "💰 Balance",
        "withdraw": "📤 Withdraw",
        "profile":  "👤 Profile",
        "channel":  "📢 Channel",
        "help":     "ℹ️ About Bot",
        "settings": "⚙️ Settings",
    },
    "bn": {
        "get_task": "📋 কাজ নিন",
        "balance":  "💰 ব্যালেন্স",
        "withdraw": "📤 উত্তোলন",
        "profile":  "👤 প্রোফাইল",
        "channel":  "📢 চ্যানেল",
        "help":     "ℹ️ বট সম্পর্কে",
        "settings": "⚙️ সেটিংস",
    },
}

BTN_GET_TASK = {MENU_LABELS["en"]["get_task"], MENU_LABELS["bn"]["get_task"], "Get Task", "কাজ নিন"}
BTN_BALANCE  = {MENU_LABELS["en"]["balance"],  MENU_LABELS["bn"]["balance"]}
BTN_WITHDRAW = {MENU_LABELS["en"]["withdraw"], MENU_LABELS["bn"]["withdraw"]}
BTN_PROFILE  = {MENU_LABELS["en"]["profile"],  MENU_LABELS["bn"]["profile"]}
BTN_CHANNEL  = {MENU_LABELS["en"]["channel"],  MENU_LABELS["bn"]["channel"]}
BTN_HELP     = {
    MENU_LABELS["en"]["help"],
    MENU_LABELS["bn"]["help"],
    "ℹ️ Help",
    "ℹ️ সাহায্য",
    "About Bot",
    "বট সম্পর্কে",
}
BTN_ABOUT_BOT = BTN_HELP
BTN_SETTINGS = {MENU_LABELS["en"]["settings"], MENU_LABELS["bn"]["settings"]}

# Dynamic Task Reply Keyboard matching labels & prefixes (EN & BN)
TASK_NORMAL_PREFIXES = ("📄 Normal Task", "📄 Normal কাজ")
TASK_2FA_PREFIXES = ("🔐 2FA Task", "🔐 2FA কাজ")
BTN_TASK_READY_CONFIRM = {
    "✅ Confirm If Everything Is Ready",
    "✅ সবকিছু ঠিক থাকলে কনফার্ম করুন",
}
BTN_TASK_FINAL_SUBMIT = {
    "✅ Confirm & Submit",
    "✅ নিশ্চিত ও সাবমিট করুন",
}
BTN_TASK_EDIT_2FA = {
    "✏️ Change 2FA Key",
    "✏️ 2FA কী পরিবর্তন করুন",
}
BTN_TASK_RETRY_RECOVERY = {
    "🔄 Retry Verification",
    "🔄 আবার যাচাই করুন",
}
BTN_TASK_CANCEL = {
    "❌ Cancel",
    "❌ বাতিল",
    "Cancel",
    "বাতিল",
}

# Bottom Reply Keyboard labels for non-task sections (Balance, Profile, Settings, Withdraw, Channel, Help)
BTN_BACK_TO_MENU = {
    "🏠 Back to Menu",
    "🏠 মেনুতে ফিরুন",
    "Back to Menu",
    "মেনুতে ফিরুন",
}
BTN_LANG_EN = {"🇬🇧 English", "English"}
BTN_LANG_BN = {"🇧🇩 বাংলা", "বাংলা"}

WD_METHOD_TEXT_TO_CODE = {
    "💳 Binance Pay": "binance_pay",
    "🪙 BSC USDT": "bsc_usdt",
    "📱 bKash": "bkash",
    "📱 Nagad": "nagad",
}
BTN_WD_CONFIRM = {"✅ Confirm", "✅ নিশ্চিত করুন"}
BTN_WD_EDIT = {"✏️ Edit", "✏️ পরিবর্তন করুন"}


def tr(lang: str, en_text: str, bn_text: str) -> str:
    """Return Bangla text when lang == 'bn', otherwise English."""
    return bn_text if lang == "bn" else en_text
