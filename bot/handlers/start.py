"""/start, /help, /settings, Channel, Back-to-Menu, and per-user language selection handlers (English & Bangla).
Uses bottom Reply Keyboards (ReplyKeyboardMarkup) consistently instead of inline buttons below messages."""

from __future__ import annotations

import asyncio
import html
import logging

from aiogram import Router, F
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, URLInputFile

from bot.api_client import api, APIError
from bot.i18n import (
    BTN_ABOUT_BOT,
    BTN_BACK_TO_MENU,
    BTN_CHANNEL,
    BTN_HELP,
    BTN_LANG_BN,
    BTN_LANG_EN,
    BTN_SETTINGS,
    cache_user_lang,
    format_rate,
    format_usd_bdt,
    get_known_user_lang,
    get_user_lang,
    normalize_lang,
    parse_bdt_rate,
    set_user_lang,
    tr,
)
from bot.keyboards import (
    back_to_menu_reply_keyboard,
    help_reply_keyboard,
    language_reply_keyboard,
    main_menu_keyboard,
)
from bot.middleware import (
    is_user_registered,
    mark_user_registered,
    needs_profile_sync,
    parse_referral_payload,
)
from bot.welcome_cache import welcome_cache

logger = logging.getLogger(__name__)
router = Router(name="start")

# Keep strong references to fire-and-forget profile sync tasks so Python GC never drops them
_bg_tasks: set[asyncio.Task] = set()

_BILINGUAL_LANG_PROMPT = (
    "🌐 <b>আপনি কোন ভাষা ব্যবহার করতে যাচ্ছেন?</b>\n"
    "<b>Which language do you want to use?</b>\n\n"
    "দয়া করে নিচের মেনু থেকে আপনার পছন্দের ভাষা বেছে নিন।\n"
    "Please select your preferred language from the bottom menu:"
)

_SETTINGS_TEXT = {
    "en": (
        "⚙️ <b>Settings</b>\n\n"
        "🌐 <b>Current Language:</b> 🇬🇧 English\n\n"
        "Choose your preferred language from the bottom menu.\n"
        "<i>This setting applies only to your account.</i>"
    ),
    "bn": (
        "⚙️ <b>সেটিংস</b>\n\n"
        "🌐 <b>বর্তমান ভাষা:</b> 🇧🇩 বাংলা (Bangla)\n\n"
        "নিচের মেনু থেকে আপনার পছন্দের ভাষা বেছে নিন।\n"
        "<i>এই পরিবর্তন শুধুমাত্র আপনার অ্যাকাউন্টের জন্য প্রযোজ্য।</i>"
    ),
}

# Small bounded template caches keyed by (lang, dynamic_values_tuple) for <0.01ms About Bot / Channel replies
_ABOUT_BOT_CACHE: dict[tuple, str] = {}
_CHANNEL_MSG_CACHE: dict[tuple[str, str], str] = {}


async def _sync_user_profile_bg(tg_id: int, username: str, full_name: str) -> None:
    """Non-blocking background sync of Telegram username/full_name for already-registered /start users."""
    try:
        user_data = await api.register_user(tg_id, username, full_name=full_name)
        mark_user_registered(tg_id, username, full_name=full_name)
        if isinstance(user_data, dict) and user_data.get("language"):
            cache_user_lang(tg_id, user_data.get("language"))
    except Exception as exc:
        logger.debug("Background profile sync failed for %s: %s", tg_id, exc)


async def _send_landing(message: Message, lang: str) -> None:
    """Serve the localized `/start` welcome message immediately from the persistent in-memory cache."""
    payload = await welcome_cache.get_or_load(lang, fetcher=api.get_welcome_message)
    markup = main_menu_keyboard(payload.lang)

    if payload.banner_url:
        if payload.banner_file_id:
            try:
                await message.answer_photo(
                    payload.banner_file_id,
                    caption=payload.text,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                return
            except Exception:
                welcome_cache.clear_banner_file_id(payload.banner_url, payload.version)

        try:
            sent = await message.answer_photo(
                URLInputFile(payload.banner_url),
                caption=payload.text,
                parse_mode="HTML",
                reply_markup=markup,
            )
            if getattr(sent, "photo", None):
                welcome_cache.set_banner_file_id(
                    payload.banner_url,
                    payload.version,
                    sent.photo[-1].file_id,
                )
            return
        except Exception:
            pass

    await message.answer(payload.text, parse_mode="HTML", reply_markup=markup)


async def _clear_non_submitting_state(message: Message, state: FSMContext) -> None:
    """Clear any active non-submitting FSM state and delete abandoned task UI messages in background."""
    try:
        data = await state.get_data()
        if data.get("is_submitting"):
            return
        chat_id = data.get("task_chat_id") or message.chat.id
        bot = message.bot
        if bot is not None:
            for key in ("task_message_id", "step_prompt_msg_id"):
                mid = data.get(key)
                if mid:
                    async def _del(b=bot, c=chat_id, m=mid):
                        try:
                            await b.delete_message(chat_id=c, message_id=m)
                        except Exception:
                            pass
                    t = asyncio.create_task(_del())
                    _bg_tasks.add(t)
                    t.add_done_callback(_bg_tasks.discard)
    except Exception:
        pass
    await state.clear()


@router.message(StateFilter("*"), CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    registered_user: dict | None = None,
) -> None:
    await _clear_non_submitting_state(message, state)
    tg_id = message.from_user.id  # type: ignore[union-attr]
    username = message.from_user.username or ""  # type: ignore[union-attr]
    full_name = getattr(message.from_user, "full_name", "") or ""  # type: ignore[union-attr]

    # Fast path 1: AutoRegisterMiddleware just registered this user on this exact update
    if isinstance(registered_user, dict):
        user_lang = normalize_lang(registered_user.get("language"))
        if not user_lang:
            await message.answer(
                _BILINGUAL_LANG_PROMPT,
                parse_mode="HTML",
                reply_markup=language_reply_keyboard(show_back=False),
            )
            return
        cache_user_lang(tg_id, user_lang)
        await _send_landing(message, user_lang)
        return

    # Fast path 2: Returning user with remembered language — serve /start INSTANTLY from memory
    known_lang = get_known_user_lang(tg_id)
    if known_lang and is_user_registered(tg_id):
        await _send_landing(message, known_lang)
        if needs_profile_sync(tg_id, username, full_name):
            task = asyncio.create_task(_sync_user_profile_bg(tg_id, username, full_name))
            _bg_tasks.add(task)
            task.add_done_callback(_bg_tasks.discard)
        return

    # Cold path (first /start before language chosen, or after bot restart without middleware hit)
    user_lang = None
    referred_by = parse_referral_payload(message.text, tg_id)
    try:
        user_data = await api.register_user(
            tg_id,
            username,
            full_name=full_name,
            referred_by=referred_by,
        )
        mark_user_registered(tg_id, username, full_name=full_name)
        user_lang = normalize_lang(user_data.get("language") if isinstance(user_data, dict) else None)
    except APIError as exc:
        logger.error("register_user failed: %s", exc)
    except Exception as exc:
        logger.error("register_user unexpected error: %s", exc)

    if not user_lang:
        await message.answer(
            _BILINGUAL_LANG_PROMPT,
            parse_mode="HTML",
            reply_markup=language_reply_keyboard(show_back=False),
        )
        return

    cache_user_lang(tg_id, user_lang)
    await _send_landing(message, user_lang)


# ── Back to Main Menu (bottom Reply Keyboard button) ─────────────────────────

@router.message(StateFilter("*"), F.text.in_(BTN_BACK_TO_MENU))
async def btn_back_to_menu(message: Message, state: FSMContext) -> None:
    await _clear_non_submitting_state(message, state)
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)
    await message.answer(
        tr(
            lang,
            "🏠 <b>Main Menu</b>\nChoose an option from the bottom menu:",
            "🏠 <b>মূল মেনু</b>\nনিচের মেনু থেকে একটি অপশন বেছে নিন:",
        ),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── Language selection via bottom Reply Keyboard ─────────────────────────────

async def _apply_language_choice(message: Message, chosen: str) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    try:
        lang = await set_user_lang(tg_id, chosen)
    except Exception as exc:
        logger.error("set_user_lang failed for %s: %s", tg_id, exc)
        await message.answer(
            "⚠️ Could not save language. Please try again.",
            reply_markup=language_reply_keyboard(show_back=True),
        )
        return

    confirm_text = tr(
        lang,
        "✅ <b>Language updated to English!</b>\nYour menu and messages are now in English.",
        "✅ <b>ভাষা বাংলায় পরিবর্তন করা হয়েছে!</b>\nএখন থেকে আপনার মেনু এবং মেসেজ বাংলায় দেখাবে।",
    )
    await message.answer(confirm_text, parse_mode="HTML", reply_markup=main_menu_keyboard(lang))
    await _send_landing(message, lang)


@router.message(F.text.in_(BTN_LANG_EN))
async def btn_lang_english(message: Message) -> None:
    await _apply_language_choice(message, "en")


@router.message(F.text.in_(BTN_LANG_BN))
async def btn_lang_bangla(message: Message) -> None:
    await _apply_language_choice(message, "bn")


# Legacy inline language callback (for older messages prior to Reply Keyboard update)
@router.callback_query(F.data.startswith("set_lang:"))
async def cb_set_language(callback: CallbackQuery) -> None:
    tg_id = callback.from_user.id
    chosen = callback.data.split(":")[1]  # "en" or "bn"  # type: ignore[union-attr]

    try:
        lang = await set_user_lang(tg_id, chosen)
    except Exception as exc:
        logger.error("set_user_lang failed for %s: %s", tg_id, exc)
        await callback.answer("⚠️ Could not save language. Please try again.", show_alert=True)
        return

    await callback.answer(
        tr(lang, "Language set to English 🇬🇧", "ভাষা বাংলা নির্ধারণ করা হয়েছে 🇧🇩")
    )

    confirm_text = tr(
        lang,
        "✅ <b>Language updated to English!</b>\nYour menu and messages are now in English.",
        "✅ <b>ভাষা বাংলায় পরিবর্তন করা হয়েছে!</b>\nএখন থেকে আপনার মেনু এবং মেসেজ বাংলায় দেখাবে।",
    )
    try:
        await callback.message.edit_text(confirm_text, parse_mode="HTML")  # type: ignore[union-attr]
    except Exception:
        pass

    await _send_landing(callback.message, lang)  # type: ignore[arg-type]


# ── Settings menu (bottom Reply Keyboard — zero inline buttons) ──────────────

async def _show_settings(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)
    text = _SETTINGS_TEXT["bn"] if lang == "bn" else _SETTINGS_TEXT["en"]
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=language_reply_keyboard(show_back=True, lang=lang),
    )


@router.message(StateFilter("*"), Command("settings"))
async def cmd_settings(message: Message, state: FSMContext) -> None:
    await _clear_non_submitting_state(message, state)
    await _show_settings(message)


@router.message(StateFilter("*"), F.text.in_(BTN_SETTINGS))
async def btn_settings(message: Message, state: FSMContext) -> None:
    await _clear_non_submitting_state(message, state)
    await _show_settings(message)


# ── About Bot & Channel (bottom Reply Keyboards — zero inline buttons) ──────

def _parse_float(raw, default: float) -> float:
    try:
        if raw in (None, ""):
            return default
        return float(raw)
    except (ValueError, TypeError):
        return default


def _parse_int(raw, default: int, minimum: int = 0) -> int:
    try:
        if raw in (None, ""):
            return default
        val = int(float(raw))
        return val if val >= minimum else default
    except (ValueError, TypeError):
        return default


def build_about_bot_text(lang: str, s: dict | None = None) -> str:
    """Build (and memoize by active settings tuple) the full localized 'About Bot / বট সম্পর্কে' guide."""
    cfg = s if isinstance(s, dict) else {}
    norm_lang = "bn" if lang == "bn" else "en"
    cache_key = (
        norm_lang,
        str(cfg.get("usd_to_bdt_rate") or ""),
        str(cfg.get("normal_rate") or ""),
        str(cfg.get("two_fa_rate") or ""),
        str(cfg.get("min_withdrawal") or ""),
        str(cfg.get("strike_limit") or ""),
        str(cfg.get("submission_rate_limit_minutes") or ""),
        str(cfg.get("support_username") or ""),
        str(cfg.get("news_channel") or cfg.get("channel_link") or ""),
    )
    cached = _ABOUT_BOT_CACHE.get(cache_key)
    if cached is not None:
        return cached

    bdt_rate = parse_bdt_rate(cfg)
    normal_rate = _parse_float(cfg.get("normal_rate"), 0.30)
    two_fa_rate = _parse_float(cfg.get("two_fa_rate"), 0.50)
    min_wd = _parse_float(cfg.get("min_withdrawal"), 5.00)
    strike_limit = _parse_int(cfg.get("strike_limit"), 5, minimum=1)
    rate_limit_min = _parse_int(cfg.get("submission_rate_limit_minutes"), 7, minimum=0)

    normal_disp = format_usd_bdt(normal_rate, bdt_rate)
    two_fa_disp = format_usd_bdt(two_fa_rate, bdt_rate)
    min_wd_disp = format_usd_bdt(min_wd, bdt_rate)
    rate_disp = format_rate(bdt_rate)

    raw_support = str(cfg.get("support_username") or "").strip()
    if raw_support:
        sup_handle = raw_support if raw_support.startswith(("@", "http://", "https://")) else f"@{raw_support}"
        support_en = html.escape(sup_handle)
        support_bn = html.escape(sup_handle)
    else:
        support_en = "Not configured yet"
        support_bn = "এখনো যুক্ত করা হয়নি"

    raw_channel = str(cfg.get("news_channel") or cfg.get("channel_link") or "").strip()
    if raw_channel:
        safe_ch = html.escape(raw_channel)
        if raw_channel.startswith(("http://", "https://")):
            channel_en = f'<a href="{safe_ch}">{safe_ch}</a>'
            channel_bn = channel_en
        else:
            ch_handle = safe_ch if safe_ch.startswith("@") else f"@{safe_ch}"
            channel_en = ch_handle
            channel_bn = ch_handle
    else:
        channel_en = "Not configured yet"
        channel_bn = "এখনো যুক্ত করা হয়নি"

    if rate_limit_min > 0:
        rl_en = f"• 🚦 <b>Rate Limit:</b> Max <b>2 Gmail submissions</b> per rolling <b>{rate_limit_min}-minute</b> window (with a live remaining countdown if reached)."
        rl_bn = f"• 🚦 <b>সাবমিশন লিমিট:</b> প্রতি রোলিং <b>{rate_limit_min} মিনিটে</b> সর্বোচ্চ <b>২টি জিমেইল</b> সাবমিট করা যাবে (লিমিট পূর্ণ হলে লাইভ কাউন্টডাউন দেখাবে)।"
    else:
        rl_en = "• 🚦 <b>Rate Limit:</b> Currently no submission cooldown window is active."
        rl_bn = "• 🚦 <b>সাবমিশন লিমিট:</b> বর্তমানে কোনো সাবমিশন কুলডাউন লিমিট চালু নেই।"

    rendered = tr(
        norm_lang,
        "ℹ️ <b>About Bot</b>\n\n"
        "📌 <b>How It Works</b>\n"
        "1️⃣ Tap <b>Get Task</b> and choose <b>Normal</b> or <b>2FA</b>.\n"
        "2️⃣ Create the Gmail account using the exact provided email, password & recovery email.\n"
        "3️⃣ Confirm and submit your completed account (add the 2FA key for 2FA tasks).\n"
        "4️⃣ Track your last 7 days of submissions in <b>Profile</b> and <b>Withdraw</b> approved earnings!\n\n"
        "💰 <b>Current Rewards & Rates</b>\n"
        f"• 📄 Normal Task: <b>{normal_disp}</b>\n"
        f"• 🔐 2FA Task: <b>{two_fa_disp}</b>\n"
        f"• 💱 Exchange Rate: <b>$1 = {rate_disp}</b>\n"
        f"• 📤 Min Withdrawal: <b>{min_wd_disp}</b>\n\n"
        "⚠️ <b>Rules & Restrictions</b>\n"
        "• ⏳ <b>10-Minute Expiry:</b> Every assigned task expires in <b>10 minutes</b> — submit before time runs out or start a new task.\n"
        f"{rl_en}\n"
        "• 🔒 <b>Cancel Policy:</b> You can tap <b>Cancel</b> before final submission, but once submitted to admin it is locked and cannot be cancelled.\n"
        f"• 🚫 <b>Strikes & Auto-Ban:</b> Submit valid accounts only. Reaching <b>{strike_limit} consecutive strikes</b> automatically bans your account (approvals reset consecutive strikes). Fraud = permanent ban.\n\n"
        "📞 <b>Support & Official Channel</b>\n"
        f"• 🛟 Support: {support_en}\n"
        f"• 📢 News Channel: {channel_en}\n\n"
        "📋 <b>Commands</b>\n"
        "/start — Main menu\n"
        "/settings — Change language (English / বাংলা)\n"
        "/about or /help — About Bot & rules",
        "ℹ️ <b>বট সম্পর্কে</b>\n\n"
        "📌 <b>কাজের নিয়মাবলী</b>\n"
        "1️⃣ <b>কাজ নিন</b> বাটনে ট্যাপ করে <b>Normal</b> অথবা <b>2FA</b> কাজ বেছে নিন।\n"
        "2️⃣ দেওয়া জিমেইল, পাসওয়ার্ড ও রিকভারি ইমেইল হুবহু ব্যবহার করে জিমেইল অ্যাকাউন্ট তৈরি করুন।\n"
        "3️⃣ কাজ সম্পন্ন হলে কনফার্ম করে সাবমিট করুন (2FA কাজের ক্ষেত্রে 2FA কী দিন)।\n"
        "4️⃣ <b>প্রোফাইল</b> থেকে গত ৭ দিনের হিস্ট্রি দেখুন এবং অ্যাপ্রুভ হলে <b>উত্তোলন</b> করুন!\n\n"
        "💰 <b>বর্তমান রেট ও আয়</b>\n"
        f"• 📄 Normal কাজ: <b>{normal_disp}</b>\n"
        f"• 🔐 2FA কাজ: <b>{two_fa_disp}</b>\n"
        f"• 💱 ডলার রেট: <b>$1 = {rate_disp}</b>\n"
        f"• 📤 সর্বনিম্ন উত্তোলন: <b>{min_wd_disp}</b>\n\n"
        "⚠️ <b>নিয়ম ও বিধিনিষেধ</b>\n"
        "• ⏳ <b>১০ মিনিট সময়সীমা:</b> প্রতিটি কাজের মেয়াদ <b>১০ মিনিট</b> — সময়ের মধ্যে সাবমিট না করলে কাজটি এক্সপায়ার হয়ে যাবে।\n"
        f"{rl_bn}\n"
        "• 🔒 <b>বাতিল (Cancel) নিয়ম:</b> চূড়ান্ত সাবমিট করার আগে <b>বাতিল</b> করতে পারবেন; কিন্তু অ্যাডমিনের কাছে সাবমিট হয়ে গেলে তা লক হয়ে যাবে এবং বাতিল করা যাবে না।\n"
        f"• 🚫 <b>স্ট্রাইক ও অটো-ব্যান:</b> শুধুমাত্র সঠিক অ্যাকাউন্ট সাবমিট করুন। পরপর <b>{strike_limit}টি স্ট্রাইক</b> পেলে অ্যাকাউন্ট স্বয়ংক্রিয়ভাবে ব্যান হয়ে যাবে (অ্যাপ্রুভ হলে স্ট্রাইক রিসেট হয়)। প্রতারণা = স্থায়ী ব্যান।\n\n"
        "📞 <b>সাপোর্ট ও অফিসিয়াল চ্যানেল</b>\n"
        f"• 🛟 সাপোর্ট: {support_bn}\n"
        f"• 📢 নিউজ চ্যানেল: {channel_bn}\n\n"
        "📋 <b>কমান্ডসমূহ</b>\n"
        "/start — মূল মেনু\n"
        "/settings — ভাষা পরিবর্তন করুন (English / বাংলা)\n"
        "/about বা /help — বট সম্পর্কে ও নিয়মাবলী",
    )
    if len(_ABOUT_BOT_CACHE) >= 16:
        _ABOUT_BOT_CACHE.clear()
    _ABOUT_BOT_CACHE[cache_key] = rendered
    return rendered


@router.message(StateFilter("*"), Command("about", "help"))
async def cmd_help(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    await _clear_non_submitting_state(message, state)
    tg_id = message.from_user.id  # type: ignore[union-attr]
    if isinstance(bot_settings, dict):
        lang = await get_user_lang(tg_id)
        cfg = bot_settings
    else:
        lang_res, settings_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_settings(),
            return_exceptions=True,
        )
        lang = lang_res if isinstance(lang_res, str) else "en"
        cfg = settings_res if isinstance(settings_res, dict) else {}
    text = build_about_bot_text(lang, cfg)
    await message.answer(
        text,
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=help_reply_keyboard(lang),
    )


@router.message(StateFilter("*"), F.text.in_(BTN_ABOUT_BOT))
async def btn_help(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    await cmd_help(message, state, bot_settings=bot_settings)


@router.message(StateFilter("*"), F.text.in_(BTN_CHANNEL))
async def btn_channel(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    await _clear_non_submitting_state(message, state)
    tg_id = message.from_user.id  # type: ignore[union-attr]
    if isinstance(bot_settings, dict):
        lang = await get_user_lang(tg_id)
        s = bot_settings
    else:
        lang_res, settings_res = await asyncio.gather(
            get_user_lang(tg_id),
            api.get_settings(),
            return_exceptions=True,
        )
        lang = lang_res if isinstance(lang_res, str) else "en"
        s = settings_res if isinstance(settings_res, dict) else {}
    link = str(s.get("news_channel") or s.get("channel_link") or "").strip()

    if link:
        cache_key = ("bn" if lang == "bn" else "en", link)
        msg_text = _CHANNEL_MSG_CACHE.get(cache_key)
        if msg_text is None:
            safe_display = html.escape(link)
            if link.startswith(("http://", "https://")):
                safe_href = html.escape(link, quote=True)
                rendered = f'<a href="{safe_href}">{safe_display}</a>'
            elif link.startswith("@"):
                safe_href = html.escape(f"https://t.me/{link.lstrip('@')}", quote=True)
                rendered = f'<a href="{safe_href}">{safe_display}</a>'
            elif link.startswith("t.me/"):
                safe_href = html.escape(f"https://{link}", quote=True)
                rendered = f'<a href="{safe_href}">{safe_display}</a>'
            else:
                rendered = safe_display
            msg_text = tr(
                lang,
                f"📢 <b>Join our channel:</b>\n{rendered}",
                f"📢 <b>আমাদের চ্যানেলে যোগ দিন:</b>\n{rendered}",
            )
            if len(_CHANNEL_MSG_CACHE) >= 16:
                _CHANNEL_MSG_CACHE.clear()
            _CHANNEL_MSG_CACHE[cache_key] = msg_text

        await message.answer(
            msg_text,
            parse_mode="HTML",
            reply_markup=back_to_menu_reply_keyboard(lang),
        )
    else:
        await message.answer(
            tr(lang, "📢 No channel link configured yet.", "📢 এখনো কোনো চ্যানেল লিংক যুক্ত করা হয়নি।"),
            reply_markup=back_to_menu_reply_keyboard(lang),
        )


# Legacy inline Back to Menu callback (for older messages prior to Reply Keyboard update)
@router.callback_query(F.data == "back_to_menu")
async def cb_back_to_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    await callback.message.answer(  # type: ignore[union-attr]
        tr(
            lang,
            "🏠 <b>Main Menu</b>\nChoose an option below:",
            "🏠 <b>মূল মেনু</b>\nনিচ থেকে একটি অপশন বেছে নিন:",
        ),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )
