"""
Instant Telegram Bot inbox notifications for admin moderation & review actions.
Uses the Telegram Bot HTTP API directly via standard-library urllib so it works
regardless of whether the bot runs embedded or standalone, and never blocks or
breaks admin API responses when a user has blocked the bot or chat ID is invalid.
"""

from __future__ import annotations

import html
import json
import logging
import os
import threading
import urllib.error
import urllib.request
from typing import Optional

try:
    import requests
    from requests.adapters import HTTPAdapter
except ImportError:  # pragma: no cover
    requests = None
    HTTPAdapter = None

logger = logging.getLogger(__name__)

_session_lock = threading.Lock()
_http_session = None


def _get_http_session():
    """Return a persistent pooled requests.Session if requests is installed, else None."""
    global _http_session
    if requests is None:
        return None
    if _http_session is not None:
        return _http_session
    with _session_lock:
        if _http_session is None:
            sess = requests.Session()
            if HTTPAdapter is not None:
                adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
                sess.mount("https://", adapter)
                sess.mount("http://", adapter)
            _http_session = sess
        return _http_session


def _esc(val: object) -> str:
    return html.escape("" if val is None else str(val))


def send_telegram_notification(telegram_id: int | None, text: str) -> bool:
    """Send an HTML notification message to *telegram_id* via the Telegram Bot API.
    Reuses a persistent TLS connection pool when available. Returns True if delivered, False otherwise. Never raises."""
    if not telegram_id:
        return False
    try:
        chat_id = int(telegram_id)
        if chat_id <= 0:
            return False
    except (ValueError, TypeError):
        return False

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        logger.debug("[NOTIFY] BOT_TOKEN not set; skipping notification to %s", chat_id)
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload_dict = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    sess = _get_http_session()
    if sess is not None:
        try:
            resp = sess.post(url, json=payload_dict, timeout=8)
            if 200 <= resp.status_code < 300:
                return True
            logger.warning(
                "[NOTIFY] Telegram API HTTP %s for chat_id=%s: %s",
                resp.status_code, chat_id, (resp.text or "")[:200],
            )
            return False
        except Exception as exc:
            logger.warning("[NOTIFY] Failed to notify chat_id=%s: %s", chat_id, exc)
            return False

    payload = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="ignore")
        except Exception:
            body = ""
        # Common expected cases: 403 bot blocked by user, 400 chat not found
        logger.warning(
            "[NOTIFY] Telegram API HTTP %s for chat_id=%s: %s",
            exc.code, chat_id, body[:200],
        )
        return False
    except Exception as exc:
        logger.warning("[NOTIFY] Failed to notify chat_id=%s: %s", chat_id, exc)
        return False


def notify_submission_approved(
    telegram_id: int,
    submission_id: int,
    submission_type: str,
    email: str,
    reward: float,
    new_balance: Optional[float] = None,
) -> None:
    lines = [
        "✅ <b>Submission Approved!</b>\n",
        f"📋 <b>Task ID:</b> #{submission_id} ({_esc(submission_type.upper())})",
        f"📧 <b>Account:</b> <code>{_esc(email)}</code>",
        f"💵 <b>Reward Credited:</b> <b>+${reward:.2f}</b>",
    ]
    if new_balance is not None:
        lines.append(f"💰 <b>Available Balance:</b> <b>${new_balance:.2f}</b>")
    lines.append("\nThank you for your work! 🎉")
    send_telegram_notification(telegram_id, "\n".join(lines))


def notify_submission_rejected(
    telegram_id: int,
    submission_id: int,
    submission_type: str,
    email: str,
    strikes: int,
    auto_banned: bool = False,
    reason: Optional[str] = None,
    strike_limit: int = 5,
) -> None:
    lines = [
        "❌ <b>Submission Rejected</b>\n",
        f"📋 <b>Task ID:</b> #{submission_id} ({_esc(submission_type.upper())})",
        f"📧 <b>Account:</b> <code>{_esc(email)}</code>",
    ]
    clean_reason = (reason or "").strip()
    if clean_reason:
        lines.append(f"📝 <b>Note:</b> {_esc(clean_reason)}")
    lines.append(f"⚠️ <b>Consecutive Strikes:</b> {strikes}/{strike_limit} ({strike_limit} consecutive strikes = auto-ban)")
    if auto_banned:
        lines.append(
            f"\n🚫 <b>Account Auto-Banned:</b> You reached {strike_limit} consecutive strikes, "
            "so your account has been automatically banned. Contact support if you believe this is a mistake."
        )
    else:
        lines.append(
            "\nPlease verify your account details carefully before submitting again. "
            "An approved submission resets your consecutive strike count."
        )
    send_telegram_notification(telegram_id, "\n".join(lines))


def notify_withdrawal_approved(
    telegram_id: int,
    withdrawal_id: int,
    method: str,
    wallet_or_number: str,
    amount: float,
) -> None:
    lines = [
        "✅ <b>Withdrawal Approved!</b>\n",
        f"🧾 <b>Request ID:</b> #{withdrawal_id}",
        f"💳 <b>Method:</b> {_esc(method)}",
        f"📍 <b>Destination:</b> <code>{_esc(wallet_or_number)}</code>",
        f"💵 <b>Amount:</b> <b>${amount:.2f}</b>\n",
        "Your payout has been approved and processed. 🎉",
    ]
    send_telegram_notification(telegram_id, "\n".join(lines))


def notify_withdrawal_rejected(
    telegram_id: int,
    withdrawal_id: int,
    amount: float,
    new_balance: Optional[float] = None,
    reason: Optional[str] = None,
) -> None:
    lines = [
        "❌ <b>Withdrawal Rejected &amp; Refunded</b>\n",
        f"🧾 <b>Request ID:</b> #{withdrawal_id}",
        f"💵 <b>Refunded Amount:</b> <b>+${amount:.2f}</b>",
    ]
    clean_reason = (reason or "").strip()
    if clean_reason:
        lines.append(f"📝 <b>Note:</b> {_esc(clean_reason)}")
    if new_balance is not None:
        lines.append(f"💰 <b>Available Balance:</b> <b>${new_balance:.2f}</b>")
    send_telegram_notification(telegram_id, "\n".join(lines))


def notify_ban_status(telegram_id: int, banned: bool, reason: Optional[str] = None) -> None:
    if banned:
        lines = [
            "🚫 <b>Account Suspended</b>\n",
            "Your account has been banned by an administrator.",
        ]
        clean_reason = (reason or "").strip()
        if clean_reason:
            lines.append(f"📝 <b>Reason:</b> {_esc(clean_reason)}")
        lines.append("\nContact support if you believe this is a mistake.")
    else:
        lines = [
            "✅ <b>Account Restored</b>\n",
            "Your account has been unbanned. You may resume using the bot.",
        ]
    send_telegram_notification(telegram_id, "\n".join(lines))


def notify_balance_adjusted(
    telegram_id: int,
    amount: float,
    new_balance: float,
    reason: Optional[str] = None,
) -> None:
    sign = "+" if amount >= 0 else "-"
    lines = [
        "💰 <b>Balance Updated by Admin</b>\n",
        f"🔄 <b>Adjustment:</b> <b>{sign}${abs(amount):.2f}</b>",
        f"💵 <b>New Available Balance:</b> <b>${new_balance:.2f}</b>",
    ]
    clean_reason = (reason or "").strip()
    if clean_reason:
        lines.append(f"📝 <b>Note:</b> {_esc(clean_reason)}")
    send_telegram_notification(telegram_id, "\n".join(lines))


def _format_bdt_usd(amount_usd: float, usd_to_bdt_rate: float = 125.0) -> str:
    rate = float(usd_to_bdt_rate) if usd_to_bdt_rate and usd_to_bdt_rate > 0 else 125.0
    usd = float(amount_usd or 0.0)
    bdt = usd * rate
    return f"৳{bdt:,.2f} (${usd:.2f})"


def _format_referred_user_label(
    username: Optional[str],
    full_name: Optional[str],
    telegram_id: int,
) -> str:
    clean_uname = (username or "").strip().lstrip("@")
    if clean_uname:
        return f"@{_esc(clean_uname)}"
    clean_name = (full_name or "").strip()
    if clean_name:
        return _esc(clean_name)
    tid_str = str(int(telegram_id))
    masked = f"***{tid_str[-4:]}" if len(tid_str) > 4 else tid_str
    return f"ইউজার #{masked}"


def notify_referral_joined(
    referrer_id: int,
    referred_telegram_id: int,
    referred_username: Optional[str] = None,
    referred_full_name: Optional[str] = None,
    bonus_usd: float = 0.0,
    usd_to_bdt_rate: float = 125.0,
    total_referrals: Optional[int] = None,
    total_referral_earnings_usd: Optional[float] = None,
    new_balance_usd: Optional[float] = None,
) -> bool:
    """Send an instant Bengali Telegram notification to the referrer when a brand-new user joins via their link.
    Always safe — catches any exception so blocked bots or network hiccups never affect /start registration."""
    try:
        who = _format_referred_user_label(referred_username, referred_full_name, referred_telegram_id)
        bonus_str = _format_bdt_usd(bonus_usd, usd_to_bdt_rate)
        lines = [
            "🎉 <b>নতুন রেফারেল জয়েন হয়েছে!</b>\n",
            f"👤 <b>নতুন ইউজার:</b> {who}",
            f"🎁 <b>রেফার বোনাস যোগ হয়েছে:</b> <b>+{bonus_str}</b>",
        ]
        if total_referrals is not None:
            lines.append(f"👥 <b>মোট রেফার:</b> {int(total_referrals)} জন")
        if total_referral_earnings_usd is not None:
            lines.append(
                f"💸 <b>রেফার থেকে মোট আয়:</b> <b>{_format_bdt_usd(total_referral_earnings_usd, usd_to_bdt_rate)}</b>"
            )
        if new_balance_usd is not None:
            lines.append(
                f"💰 <b>বর্তমান ব্যালেন্স:</b> <b>{_format_bdt_usd(new_balance_usd, usd_to_bdt_rate)}</b>"
            )
        lines.append("\nআপনার রেফারেল লিংক আরও শেয়ার করুন এবং বেশি বেশি আয় করুন! 🚀")
        return send_telegram_notification(referrer_id, "\n".join(lines))
    except Exception as exc:
        logger.warning("[NOTIFY] notify_referral_joined failed for referrer=%s: %s", referrer_id, exc)
        return False


def notify_referral_bonus(
    referrer_id: int,
    referred_telegram_id: int,
    bonus_usd: float,
    new_balance: Optional[float] = None,
) -> None:
    """Notify a referrer when their invited friend's first Gmail is approved and ref_bonus is credited."""
    lines = [
        "🤝 <b>Referral Bonus Credited!</b>\n",
        f"👤 <b>Invited User:</b> <code>{int(referred_telegram_id)}</code> completed their first approved task.",
        f"🎁 <b>Referral Bonus:</b> <b>+${float(bonus_usd):.2f}</b>",
    ]
    if new_balance is not None:
        lines.append(f"💰 <b>Available Balance:</b> <b>${float(new_balance):.2f}</b>")
    lines.append("\nKeep sharing your referral link from Profile to earn more! 🎉")
    send_telegram_notification(referrer_id, "\n".join(lines))
