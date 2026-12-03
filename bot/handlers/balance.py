"""Localized Wallet / Balance (USD + BDT) and Profile + Last 7 Days Gmail History handlers (English & Bangla)."""

from __future__ import annotations

import asyncio
import html
import logging
import os
from datetime import datetime

from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.api_client import api, APIError
from bot.i18n import (
    BTN_BALANCE,
    BTN_PROFILE,
    format_rate,
    format_usd_bdt,
    get_user_lang,
    parse_bdt_rate,
    tr,
)
from bot.keyboards import (
    balance_reply_keyboard,
    profile_history_inline_keyboard,
    profile_inline_keyboard,
    profile_reply_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="balance")

# Permanently cached bot username (0 extra Telegram API calls per Profile open)
_cached_bot_username: str | None = None
_bot_username_lock: asyncio.Lock | None = None


async def _get_bot_username(bot) -> str:
    """Resolve and cache the bot's Telegram username once in memory (safe fallback to '')."""
    global _cached_bot_username, _bot_username_lock
    if _cached_bot_username is not None:
        return _cached_bot_username

    env_name = (os.getenv("BOT_USERNAME") or "").strip().lstrip("@")
    if env_name:
        _cached_bot_username = env_name
        return _cached_bot_username

    if bot is None:
        return ""

    if _bot_username_lock is None:
        _bot_username_lock = asyncio.Lock()
    async with _bot_username_lock:
        if _cached_bot_username is not None:
            return _cached_bot_username
        try:
            me = await bot.get_me()
            uname = (getattr(me, "username", "") or "").strip().lstrip("@")
            if uname:
                _cached_bot_username = uname
                return _cached_bot_username
        except Exception as exc:
            logger.debug("Could not resolve bot username for referral link: %s", exc)
    return ""


def _parse_ref_bonus(bot_settings: dict) -> float:
    raw = bot_settings.get("ref_bonus") if isinstance(bot_settings, dict) else None
    try:
        if raw is not None and str(raw).strip() != "":
            val = float(str(raw).strip())
            if val >= 0:
                return val
    except (ValueError, TypeError):
        pass
    return 0.10


def _format_referral_section(
    tg_id: int,
    data: dict,
    bot_settings: dict,
    bot_username: str,
    lang: str,
) -> str:
    """Format the user's personal referral link, counts, earnings, and active ref_bonus rule."""
    total_refs = int(data.get("referral_count") or 0)
    qualified_refs = int(data.get("qualified_referrals") or 0)
    ref_earnings = float(data.get("referral_earnings") or 0.0)
    rate = parse_bdt_rate(bot_settings)
    ref_bonus = _parse_ref_bonus(bot_settings)

    earnings_str = format_usd_bdt(ref_earnings, rate)
    bonus_str = format_usd_bdt(ref_bonus, rate)
    if bot_username:
        ref_link = f"https://t.me/{html.escape(bot_username)}?start=ref_{tg_id}"
        link_line_en = f"🔗 <b>Your Link:</b> <code>{ref_link}</code>"
        link_line_bn = f"🔗 <b>আপনার লিংক:</b> <code>{ref_link}</code>"
    else:
        link_line_en = f"🔗 <b>Referral Code:</b> <code>ref_{tg_id}</code>"
        link_line_bn = f"🔗 <b>রেফারেল কোড:</b> <code>ref_{tg_id}</code>"

    return tr(
        lang,
        "\n\n🤝 <b>Referral Program</b>\n"
        f"{link_line_en}\n"
        f"👥 <b>Total Referrals:</b> {total_refs}  |  ✅ <b>Qualified:</b> {qualified_refs}\n"
        f"💸 <b>Referral Earnings:</b> <b>{earnings_str}</b>\n"
        f"🎁 <i>Earn {bonus_str} when a referred friend completes their 1st approved Gmail.</i>",
        "\n\n🤝 <b>রেফারেল প্রোগ্রাম</b>\n"
        f"{link_line_bn}\n"
        f"👥 <b>মোট রেফার:</b> {total_refs}  |  ✅ <b>সফল রেফার:</b> {qualified_refs}\n"
        f"💸 <b>রেফারেল আয়:</b> <b>{earnings_str}</b>\n"
        f"🎁 <i>আপনার রেফারে নতুন কেউ ১ম জিমেইল অনুমোদন পেলেই পাবেন {bonus_str} বোনাস।</i>",
    )


def _status_badge(status: str, lang: str) -> str:
    st = (status or "pending").strip().lower()
    if st == "approved":
        return tr(lang, "✅ Approved", "✅ অনুমোদিত")
    if st == "rejected":
        return tr(lang, "❌ Rejected / Not Approved", "❌ প্রত্যাখ্যাত / অনুমোদিত নয়")
    return tr(lang, "⏳ Pending", "⏳ পেন্ডিং")


def _format_short_timestamp(raw: object) -> str:
    """Format ISO/SQLite timestamp cleanly as 'DD Mon, HH:MM' for compact history lines."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt.strftime("%d %b, %H:%M")
    except Exception:
        return text[:16].replace("T", " ")


def _format_last_7_days_history(
    submissions: list[dict],
    withdrawals: list[dict],
    bot_settings: dict,
    lang: str,
    max_chars: int = 3600,
) -> str:
    """Build the dedicated Last 7 Days History view (Gmail submissions + withdrawals from >= now - 7 days)."""
    total_subs = len(submissions)
    total_wds = len(withdrawals)

    if total_subs == 0 and total_wds == 0:
        return tr(
            lang,
            "📜 <b>History (Last 7 Days)</b>\n\n"
            "<i>No Gmail submissions or withdrawal activity found in the last 7 days.</i>",
            "📜 <b>হিস্ট্রি (গত ৭ দিন)</b>\n\n"
            "<i>গত ৭ দিনে আপনার কোনো জিমেইল সাবমিশন বা উইথড্র হিস্ট্রি পাওয়া যায়নি।</i>",
        )

    rate = parse_bdt_rate(bot_settings)
    lines: list[str] = [
        tr(
            lang,
            "📜 <b>History (Last 7 Days)</b>",
            "📜 <b>হিস্ট্রি (গত ৭ দিন)</b>",
        )
    ]

    if total_subs > 0:
        approved_cnt = sum(1 for s in submissions if str(s.get("status") or "").strip().lower() == "approved")
        rejected_cnt = sum(1 for s in submissions if str(s.get("status") or "").strip().lower() == "rejected")
        pending_cnt = total_subs - approved_cnt - rejected_cnt

        lines.append(
            tr(
                lang,
                f"\n📧 <b>Gmail Submissions ({total_subs})</b>",
                f"\n📧 <b>জিমেইল সাবমিশন ({total_subs})</b>",
            )
        )
        lines.append(
            tr(
                lang,
                f"✅ Approved: <b>{approved_cnt}</b>  |  ⏳ Pending: <b>{pending_cnt}</b>  |  ❌ Rejected: <b>{rejected_cnt}</b>",
                f"✅ অনুমোদিত: <b>{approved_cnt}</b>  |  ⏳ পেন্ডিং: <b>{pending_cnt}</b>  |  ❌ প্রত্যাখ্যাত: <b>{rejected_cnt}</b>",
            )
        )

        shown = 0
        current_len = sum(len(x) + 1 for x in lines)
        sub_budget = max_chars - (700 if total_wds > 0 else 0)
        for idx, sub in enumerate(submissions, start=1):
            email_esc = html.escape(str(sub.get("email") or ""))
            sub_type = str(sub.get("submission_type") or "normal").strip().lower()
            type_tag = " [2FA]" if sub_type == "2fa" else ""
            badge = _status_badge(str(sub.get("status") or "pending"), lang)
            ts = _format_short_timestamp(sub.get("submitted_at"))
            ts_part = f" • <i>{html.escape(ts)}</i>" if ts else ""
            entry = f"{idx}. <code>{email_esc}</code>{type_tag} — {badge}{ts_part}"
            if current_len + len(entry) + 80 > sub_budget:
                remaining = total_subs - shown
                lines.append(
                    tr(
                        lang,
                        f"<i>…and {remaining} more submission(s) in the last 7 days.</i>",
                        f"<i>…এবং গত ৭ দিনে আরও {remaining}টি সাবমিশন রয়েছে।</i>",
                    )
                )
                break
            lines.append(entry)
            current_len += len(entry) + 1
            shown += 1

    if total_wds > 0:
        lines.append(
            tr(
                lang,
                f"\n💸 <b>Withdrawals ({total_wds})</b>",
                f"\n💸 <b>উইথড্র হিস্ট্রি ({total_wds})</b>",
            )
        )
        current_len = sum(len(x) + 1 for x in lines)
        shown_wd = 0
        for idx, wd in enumerate(withdrawals, start=1):
            amt_str = format_usd_bdt(float(wd.get("amount") or 0.0), rate)
            method_esc = html.escape(str(wd.get("method") or "").replace("_", " ").title())
            badge = _status_badge(str(wd.get("status") or "pending"), lang)
            ts = _format_short_timestamp(wd.get("requested_at"))
            ts_part = f" • <i>{html.escape(ts)}</i>" if ts else ""
            entry = f"{idx}. <b>{amt_str}</b> ({method_esc}) — {badge}{ts_part}"
            if current_len + len(entry) + 80 > max_chars:
                remaining = total_wds - shown_wd
                lines.append(
                    tr(
                        lang,
                        f"<i>…and {remaining} more withdrawal(s) in the last 7 days.</i>",
                        f"<i>…এবং গত ৭ দিনে আরও {remaining}টি উইথড্র রয়েছে।</i>",
                    )
                )
                break
            lines.append(entry)
            current_len += len(entry) + 1
            shown_wd += 1

    return "\n".join(lines)


def _build_profile_text(
    tg_id: int,
    data: dict,
    bot_settings: dict,
    bot_username: str,
    lang: str,
) -> str:
    """Build the clean Profile Information + Referral Link message (without inline 7-day history dump)."""
    username = html.escape(str(data.get("username") or "N/A"))
    total_completed = int(data.get("total_completed_gmails") or 0)
    total_strikes = int(data.get("total_strikes") or 0)
    is_banned = bool(data.get("is_banned", False))
    main_bal = float(data.get("main_balance") or 0.0)
    pending_bal = float(data.get("pending_balance") or 0.0)

    rate = parse_bdt_rate(bot_settings)
    main_str = format_usd_bdt(main_bal, rate)
    pending_str = format_usd_bdt(pending_bal, rate)

    strike_limit = 5
    raw_limit = bot_settings.get("strike_limit") if isinstance(bot_settings, dict) else None
    if raw_limit not in (None, ""):
        try:
            parsed_limit = int(float(raw_limit))
            if parsed_limit >= 1:
                strike_limit = parsed_limit
        except (ValueError, TypeError):
            pass

    created_raw = data.get("created_at")
    if created_raw:
        try:
            created_dt = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
            delta = datetime.now(created_dt.tzinfo) - created_dt
            days = max(delta.days, 0)
            age_str = tr(
                lang,
                f"{days} day{'s' if days != 1 else ''}",
                f"{days} দিন",
            )
        except Exception:
            age_str = "N/A"
    else:
        age_str = "N/A"

    strike_line = tr(
        lang,
        f"⚠️ <b>Consecutive Strikes:</b> {total_strikes}/{strike_limit}",
        f"⚠️ <b>ধারাবাহিক স্ট্রাইক:</b> {total_strikes}/{strike_limit}",
    )
    if is_banned or total_strikes >= strike_limit:
        strike_line += tr(
            lang,
            "\n🚫 <b>Status:</b> Banned (strike limit reached)",
            "\n🚫 <b>অবস্থা:</b> ব্যান করা হয়েছে (স্ট্রাইক সীমা পূর্ণ)",
        )
    else:
        blocked_until = data.get("block_until") or data.get("blocked_until")
        if blocked_until:
            strike_line += tr(
                lang,
                f"\n🚫 <b>Restricted until:</b> <code>{html.escape(str(blocked_until))}</code>",
                f"\n🚫 <b>সীমাবদ্ধ থাকবে:</b> <code>{html.escape(str(blocked_until))}</code>",
            )

    lang_display = "🇧🇩 বাংলা" if lang == "bn" else "🇬🇧 English"
    referral_block = _format_referral_section(tg_id, data, bot_settings, bot_username, lang)

    return tr(
        lang,
        "👤 <b>Your Profile</b>\n\n"
        f"🆔 <b>User ID:</b> <code>{tg_id}</code>\n"
        f"🏷 <b>Username:</b> @{username}\n"
        f"💵 <b>Balance:</b> <b>{main_str}</b>  |  ⏳ <b>Pending:</b> {pending_str}\n"
        f"🌐 <b>Language:</b> {lang_display}\n"
        f"✅ <b>Completed Tasks:</b> {total_completed}\n"
        f"{strike_line}\n"
        f"📅 <b>Account Age:</b> {age_str}"
        f"{referral_block}",
        "👤 <b>আপনার প্রোফাইল</b>\n\n"
        f"🆔 <b>ইউজার আইডি:</b> <code>{tg_id}</code>\n"
        f"🏷 <b>ইউজারনেম:</b> @{username}\n"
        f"💵 <b>মূল ব্যালেন্স:</b> <b>{main_str}</b>  |  ⏳ <b>পেন্ডিং:</b> {pending_str}\n"
        f"🌐 <b>ভাষা:</b> {lang_display}\n"
        f"✅ <b>সম্পন্ন কাজ:</b> {total_completed}\n"
        f"{strike_line}\n"
        f"📅 <b>অ্যাকাউন্টের বয়স:</b> {age_str}"
        f"{referral_block}",
    )


@router.message(StateFilter("*"), F.text.in_(BTN_BALANCE))
async def btn_balance(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    try:
        prev = await state.get_data()
        if not prev.get("is_submitting"):
            await state.clear()
    except Exception:
        pass

    # Parallelize independent reads; reuse middleware bot_settings when already fetched on this update
    if isinstance(bot_settings, dict):
        lang_res, bal_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_balance(tg_id),
            return_exceptions=True,
        )
        settings_res: object = bot_settings
    else:
        lang_res, bal_res, settings_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_balance(tg_id),
            api.get_settings(),
            return_exceptions=True,
        )
    lang = lang_res if isinstance(lang_res, str) else "en"

    if isinstance(bal_res, APIError):
        await message.answer(
            f"⚠️ {html.escape(bal_res.detail) if bal_res.detail else tr(lang, 'Could not fetch balance.', 'ব্যালেন্স লোড করা যায়নি।')}"
        )
        return
    if isinstance(bal_res, BaseException) or not isinstance(bal_res, dict):
        await message.answer(
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।")
        )
        return

    bot_settings = settings_res if isinstance(settings_res, dict) else {}
    rate = parse_bdt_rate(bot_settings)
    main_val = float(bal_res.get("main_balance") or 0.0)
    pending_val = float(bal_res.get("pending_balance") or 0.0)

    main_str = format_usd_bdt(main_val, rate)
    pending_str = format_usd_bdt(pending_val, rate)
    rate_str = format_rate(rate)

    text = tr(
        lang,
        "💰 <b>Your Wallet &amp; Balance</b>\n\n"
        f"💵 <b>Available:</b> <b>{main_str}</b>\n"
        f"⏳ <b>Pending:</b> {pending_str}\n"
        f"💱 <b>Rate:</b> $1 = {rate_str}\n\n"
        "<i>Pending balance is credited after admin approval.</i>",
        "💰 <b>আপনার ওয়ালেট ও ব্যালেন্স</b>\n\n"
        f"💵 <b>মূল ব্যালেন্স:</b> <b>{main_str}</b>\n"
        f"⏳ <b>পেন্ডিং ব্যালেন্স:</b> {pending_str}\n"
        f"💱 <b>বর্তমান রেট:</b> $1 = {rate_str}\n\n"
        "<i>অ্যাডমিন অনুমোদনের পর পেন্ডিং ব্যালেন্স মূল ব্যালেন্সে যোগ হবে।</i>",
    )
    await message.answer(text, parse_mode="HTML", reply_markup=balance_reply_keyboard(lang))


@router.message(StateFilter("*"), F.text.in_(BTN_PROFILE))
async def btn_profile(
    message: Message,
    state: FSMContext,
    fresh_user_info: dict | None = None,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    try:
        prev = await state.get_data()
        if not prev.get("is_submitting"):
            await state.clear()
    except Exception:
        pass

    # Parallelize only missing Profile reads (NO 7-day history fetch on initial Profile open!)
    if isinstance(fresh_user_info, dict) and isinstance(bot_settings, dict):
        lang_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            _get_bot_username(message.bot),
            return_exceptions=True,
        )
        info_res: object = fresh_user_info
        settings_res: object = bot_settings
    elif isinstance(fresh_user_info, dict):
        lang_res, settings_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_settings(),
            _get_bot_username(message.bot),
            return_exceptions=True,
        )
        info_res = fresh_user_info
    elif isinstance(bot_settings, dict):
        lang_res, info_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_user_info(tg_id),
            _get_bot_username(message.bot),
            return_exceptions=True,
        )
        settings_res = bot_settings
    else:
        lang_res, info_res, settings_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_user_info(tg_id),
            api.get_settings(),
            _get_bot_username(message.bot),
            return_exceptions=True,
        )
    lang = lang_res if isinstance(lang_res, str) else "en"

    if isinstance(info_res, APIError):
        await message.answer(
            f"⚠️ {html.escape(info_res.detail) if info_res.detail else tr(lang, 'Could not fetch profile.', 'প্রোফাইল লোড করা যায়নি।')}"
        )
        return
    if isinstance(info_res, BaseException) or not isinstance(info_res, dict):
        await message.answer(
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।")
        )
        return

    effective_settings = settings_res if isinstance(settings_res, dict) else {}
    bot_username = bot_uname_res if isinstance(bot_uname_res, str) else ""
    text = _build_profile_text(tg_id, info_res, effective_settings, bot_username, lang)

    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=profile_inline_keyboard(lang),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data == "profile:history_7d")
async def cb_profile_history_7d(
    callback: CallbackQuery,
    bot_settings: dict | None = None,
) -> None:
    """Display ONLY this user's Last 7 Days submission & withdrawal history with Back to Profile button."""
    try:
        await callback.answer()
    except Exception:
        pass

    tg_id = callback.from_user.id
    if isinstance(bot_settings, dict):
        lang_res, subs_res, wds_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_user_submissions(tg_id, days=7),
            api.get_user_withdrawals(tg_id, days=7),
            return_exceptions=True,
        )
        settings_res: object = bot_settings
    else:
        lang_res, subs_res, wds_res, settings_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_user_submissions(tg_id, days=7),
            api.get_user_withdrawals(tg_id, days=7),
            api.get_settings(),
            return_exceptions=True,
        )

    lang = lang_res if isinstance(lang_res, str) else "en"
    recent_subs = subs_res if isinstance(subs_res, list) else []
    recent_wds = wds_res if isinstance(wds_res, list) else []
    effective_settings = settings_res if isinstance(settings_res, dict) else {}

    if isinstance(subs_res, BaseException):
        logger.warning("Could not fetch 7-day submissions for %s: %s", tg_id, subs_res)
    if isinstance(wds_res, BaseException):
        logger.warning("Could not fetch 7-day withdrawals for %s: %s", tg_id, wds_res)

    history_text = _format_last_7_days_history(recent_subs, recent_wds, effective_settings, lang)
    markup = profile_history_inline_keyboard(lang)

    if callback.message is not None:
        try:
            await callback.message.edit_text(
                history_text,
                parse_mode="HTML",
                reply_markup=markup,
                disable_web_page_preview=True,
            )
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await callback.message.answer(
                    history_text,
                    parse_mode="HTML",
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )


@router.callback_query(F.data == "profile:back")
async def cb_profile_back(
    callback: CallbackQuery,
    fresh_user_info: dict | None = None,
    bot_settings: dict | None = None,
) -> None:
    """Return cleanly from Last 7 Days History back to the Profile view in place."""
    try:
        await callback.answer()
    except Exception:
        pass

    tg_id = callback.from_user.id
    bot = callback.bot
    if isinstance(fresh_user_info, dict) and isinstance(bot_settings, dict):
        lang_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            _get_bot_username(bot),
            return_exceptions=True,
        )
        info_res: object = fresh_user_info
        settings_res: object = bot_settings
    elif isinstance(bot_settings, dict):
        lang_res, info_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_user_info(tg_id),
            _get_bot_username(bot),
            return_exceptions=True,
        )
        settings_res = bot_settings
    else:
        lang_res, info_res, settings_res, bot_uname_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_user_info(tg_id),
            api.get_settings(),
            _get_bot_username(bot),
            return_exceptions=True,
        )

    lang = lang_res if isinstance(lang_res, str) else "en"
    if not isinstance(info_res, dict):
        if callback.message is not None:
            await callback.message.answer(
                tr(lang, "⚠️ Could not load profile. Please try again.", "⚠️ প্রোফাইল লোড করা যায়নি। আবার চেষ্টা করুন।")
            )
        return

    effective_settings = settings_res if isinstance(settings_res, dict) else {}
    bot_username = bot_uname_res if isinstance(bot_uname_res, str) else ""
    text = _build_profile_text(tg_id, info_res, effective_settings, bot_username, lang)
    markup = profile_inline_keyboard(lang)

    if callback.message is not None:
        try:
            await callback.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=markup,
                disable_web_page_preview=True,
            )
        except TelegramBadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                await callback.message.answer(
                    text,
                    parse_mode="HTML",
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )
