"""Localized Wallet / Balance (USD + BDT) and Profile handlers (English & Bangla)."""

from __future__ import annotations

import logging
from datetime import datetime

from aiogram import Router, F
from aiogram.types import Message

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
from bot.keyboards import back_to_menu_keyboard

logger = logging.getLogger(__name__)
router = Router(name="balance")


@router.message(F.text.in_(BTN_BALANCE))
async def btn_balance(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)

    try:
        data = await api.get_balance(tg_id)
    except APIError as exc:
        await message.answer(
            f"⚠️ {exc.detail or tr(lang, 'Could not fetch balance.', 'ব্যালেন্স লোড করা যায়নি।')}"
        )
        return
    except Exception:
        await message.answer(
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।")
        )
        return

    try:
        bot_settings = await api.get_settings()
    except Exception:
        bot_settings = {}

    rate = parse_bdt_rate(bot_settings)
    main_val = float(data.get("main_balance") or 0.0)
    pending_val = float(data.get("pending_balance") or 0.0)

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
    await message.answer(text, parse_mode="HTML", reply_markup=back_to_menu_keyboard(lang))


@router.message(F.text.in_(BTN_PROFILE))
async def btn_profile(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)

    try:
        data = await api.get_user_info(tg_id)
    except APIError as exc:
        await message.answer(
            f"⚠️ {exc.detail or tr(lang, 'Could not fetch profile.', 'প্রোফাইল লোড করা যায়নি।')}"
        )
        return
    except Exception:
        await message.answer(
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।")
        )
        return

    username = data.get("username") or "N/A"
    total_completed = data.get("total_completed_gmails", 0)
    total_strikes = int(data.get("total_strikes") or 0)
    is_banned = bool(data.get("is_banned", False))

    strike_limit = 5
    try:
        bot_settings = await api.get_settings()
        raw_limit = bot_settings.get("strike_limit") if isinstance(bot_settings, dict) else None
        if raw_limit not in (None, ""):
            parsed_limit = int(float(raw_limit))
            if parsed_limit >= 1:
                strike_limit = parsed_limit
    except Exception:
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
                f"\n🚫 <b>Restricted until:</b> <code>{blocked_until}</code>",
                f"\n🚫 <b>সীমাবদ্ধ থাকবে:</b> <code>{blocked_until}</code>",
            )

    lang_display = "🇧🇩 বাংলা" if lang == "bn" else "🇬🇧 English"

    text = tr(
        lang,
        "👤 <b>Your Profile</b>\n\n"
        f"🏷 <b>Username:</b> @{username}\n"
        f"🌐 <b>Language:</b> {lang_display}\n"
        f"✅ <b>Completed Tasks:</b> {total_completed}\n"
        f"{strike_line}\n"
        f"📅 <b>Account Age:</b> {age_str}",
        "👤 <b>আপনার প্রোফাইল</b>\n\n"
        f"🏷 <b>ইউজারনেম:</b> @{username}\n"
        f"🌐 <b>ভাষা:</b> {lang_display}\n"
        f"✅ <b>সম্পন্ন কাজ:</b> {total_completed}\n"
        f"{strike_line}\n"
        f"📅 <b>অ্যাকাউন্টের বয়স:</b> {age_str}",
    )
    await message.answer(text, parse_mode="HTML", reply_markup=back_to_menu_keyboard(lang))
