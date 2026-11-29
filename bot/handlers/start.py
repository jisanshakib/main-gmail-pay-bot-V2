"""/start, /help, /settings, Channel, Back-to-Menu, and per-user language selection handlers (English & Bangla).
Uses bottom Reply Keyboards (ReplyKeyboardMarkup) consistently instead of inline buttons below messages."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Router, F
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, URLInputFile

from bot.api_client import api, APIError
from bot.i18n import (
    BTN_BACK_TO_MENU,
    BTN_CHANNEL,
    BTN_HELP,
    BTN_LANG_BN,
    BTN_LANG_EN,
    BTN_SETTINGS,
    cache_user_lang,
    get_user_lang,
    normalize_lang,
    set_user_lang,
    tr,
)
from bot.keyboards import (
    back_to_menu_reply_keyboard,
    help_reply_keyboard,
    language_reply_keyboard,
    main_menu_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="start")


async def _send_landing(message: Message, lang: str) -> None:
    """Build and send the localized dynamic landing page with the standard bottom main menu."""
    try:
        s = await api.get_settings()
    except Exception:
        s = {}

    bot_name = s.get("bot_name", "Gmail Bot")
    description = s.get("bot_description") or tr(
        lang,
        "Welcome! Complete Gmail tasks and earn rewards. 💰",
        "স্বাগতম! জিমেইল কাজ সম্পন্ন করুন এবং আয় করুন। 💰",
    )
    channel_link = s.get("news_channel") or s.get("channel_link", "")
    support_user = s.get("support_username", "")
    banner_url = s.get("banner_image_url", "")
    news = s.get("news", "")

    lines = [
        tr(lang, f"<b>👋 Welcome to {bot_name}!</b>\n", f"<b>👋 {bot_name}-এ স্বাগতম!</b>\n")
    ]
    if description:
        lines.append(f"{description}\n")
    if news:
        lines.append(
            tr(lang, f"📰 <b>Latest News:</b> {news}\n", f"📰 <b>সর্বশেষ খবর:</b> {news}\n")
        )
    if channel_link:
        lines.append(
            tr(
                lang,
                f"📢 <b>Join our channel:</b> <a href=\"{channel_link}\">Click Here</a>\n",
                f"📢 <b>আমাদের চ্যানেলে যোগ দিন:</b> <a href=\"{channel_link}\">এখানে ক্লিক করুন</a>\n",
            )
        )
    if support_user:
        handle = support_user if support_user.startswith("@") else f"@{support_user}"
        lines.append(
            tr(lang, f"🛟 <b>Support:</b> {handle}\n", f"🛟 <b>সাপোর্ট:</b> {handle}\n")
        )
    lines.append(
        tr(lang, "Use the menu below to get started. ⬇️", "শুরু করতে নিচের মেনু ব্যবহার করুন। ⬇️")
    )

    text = "\n".join(lines)

    if banner_url:
        try:
            await message.answer_photo(
                URLInputFile(banner_url),
                caption=text,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            return
        except Exception:
            pass

    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_keyboard(lang))


@router.message(StateFilter("*"), CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    tg_id = message.from_user.id  # type: ignore[union-attr]
    username = message.from_user.username  # type: ignore[union-attr]

    # Register / update user and check if they already chose a language
    user_lang = None
    try:
        user_data = await api.register_user(tg_id, username or "")
        user_lang = normalize_lang(user_data.get("language") if isinstance(user_data, dict) else None)
    except APIError as exc:
        logger.error("register_user failed: %s", exc)
    except Exception as exc:
        logger.error("register_user unexpected error: %s", exc)

    if not user_lang:
        # Brand-new user — prompt in BOTH Bangla and English using bottom Reply Keyboard
        prompt = (
            "🌐 <b>আপনি কোন ভাষা ব্যবহার করতে যাচ্ছেন?</b>\n"
            "<b>Which language do you want to use?</b>\n\n"
            "দয়া করে নিচের মেনু থেকে আপনার পছন্দের ভাষা বেছে নিন।\n"
            "Please select your preferred language from the bottom menu:"
        )
        await message.answer(
            prompt,
            parse_mode="HTML",
            reply_markup=language_reply_keyboard(show_back=False),
        )
        return

    cache_user_lang(tg_id, user_lang)
    await _send_landing(message, user_lang)


# ── Back to Main Menu (bottom Reply Keyboard button) ─────────────────────────

@router.message(StateFilter("*"), F.text.in_(BTN_BACK_TO_MENU))
async def btn_back_to_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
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
    current_name = "🇧🇩 বাংলা (Bangla)" if lang == "bn" else "🇬🇧 English"

    text = tr(
        lang,
        f"⚙️ <b>Settings</b>\n\n"
        f"🌐 <b>Current Language:</b> {current_name}\n\n"
        "Choose your preferred language from the bottom menu.\n"
        "<i>This setting applies only to your account.</i>",
        f"⚙️ <b>সেটিংস</b>\n\n"
        f"🌐 <b>বর্তমান ভাষা:</b> {current_name}\n\n"
        "নিচের মেনু থেকে আপনার পছন্দের ভাষা বেছে নিন।\n"
        "<i>এই পরিবর্তন শুধুমাত্র আপনার অ্যাকাউন্টের জন্য প্রযোজ্য।</i>",
    )
    await message.answer(
        text,
        parse_mode="HTML",
        reply_markup=language_reply_keyboard(show_back=True, lang=lang),
    )


@router.message(Command("settings"))
async def cmd_settings(message: Message) -> None:
    await _show_settings(message)


@router.message(F.text.in_(BTN_SETTINGS))
async def btn_settings(message: Message) -> None:
    await _show_settings(message)


# ── Help & Channel (bottom Reply Keyboards — zero inline buttons) ────────────

@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang_res, settings_res = await asyncio.gather(
        get_user_lang(tg_id),
        api.get_settings(),
        return_exceptions=True,
    )
    lang = lang_res if isinstance(lang_res, str) else "en"
    strike_limit = 5
    if isinstance(settings_res, dict):
        raw_limit = settings_res.get("strike_limit")
        if raw_limit not in (None, ""):
            try:
                parsed = int(float(raw_limit))
                if parsed >= 1:
                    strike_limit = parsed
            except (ValueError, TypeError):
                pass

    text = tr(
        lang,
        "<b>ℹ️ How to use this bot</b>\n\n"
        "1️⃣ <b>Get Task</b> — receive generated credentials & a recovery email\n"
        "2️⃣ Create the Gmail account using that recovery email\n"
        "3️⃣ <b>Submit</b> the completed account (Normal or 2FA)\n"
        "4️⃣ Create unlimited more Gmails anytime — even while earlier submissions are pending!\n"
        "5️⃣ <b>Withdraw</b> your earnings once approved!\n\n"
        "📋 <b>Commands</b>\n"
        "/start — Main menu\n"
        "/settings — Change language (English / বাংলা)\n"
        "/help — This help message\n\n"
        "⚠️ <b>Rules</b>\n"
        "• Submit valid accounts only\n"
        f"• {strike_limit} consecutive strikes = automatic account ban\n"
        "• Fraudulent activity = permanent ban",
        "<b>ℹ️ এই বটটি যেভাবে ব্যবহার করবেন</b>\n\n"
        "1️⃣ <b>কাজ নিন</b> — দেওয়া জিমেইল তথ্য ও রিকভারি ইমেইল নিন\n"
        "2️⃣ ওই রিকভারি ইমেইল ব্যবহার করে নতুন জিমেইল অ্যাকাউন্ট তৈরি করুন\n"
        "3️⃣ অ্যাকাউন্টটি <b>সাবমিট</b> করুন (নরমাল বা 2FA)\n"
        "4️⃣ আগের সাবমিশন পেন্ডিং থাকলেও যেকোনো সময় আনলিমিটেড নতুন জিমেইল তৈরি ও সাবমিট করুন!\n"
        "5️⃣ অনুমোদিত হলে আপনার আয় <b>উত্তোলন</b> করুন!\n\n"
        "📋 <b>কমান্ডসমূহ</b>\n"
        "/start — মূল মেনু\n"
        "/settings — ভাষা পরিবর্তন করুন (English / বাংলা)\n"
        "/help — সাহায্য মেসেজ\n\n"
        "⚠️ <b>নিয়মাবলী</b>\n"
        "• শুধুমাত্র সঠিক অ্যাকাউন্ট সাবমিট করুন\n"
        f"• পরপর {strike_limit}টি স্ট্রাইক = অ্যাকাউন্ট স্বয়ংক্রিয়ভাবে ব্যান হবে\n"
        "• প্রতারণামূলক কাজ = স্থায়ী ব্যান",
    )
    await message.answer(text, parse_mode="HTML", reply_markup=help_reply_keyboard(lang))


@router.message(F.text.in_(BTN_HELP))
async def btn_help(message: Message) -> None:
    await cmd_help(message)


@router.message(F.text.in_(BTN_CHANNEL))
async def btn_channel(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang_res, settings_res = await asyncio.gather(
        get_user_lang(tg_id),
        api.get_settings(),
        return_exceptions=True,
    )
    lang = lang_res if isinstance(lang_res, str) else "en"
    s = settings_res if isinstance(settings_res, dict) else {}
    link = s.get("news_channel") or s.get("channel_link", "")

    if link:
        await message.answer(
            tr(
                lang,
                f"📢 <b>Join our channel:</b>\n<a href=\"{link}\">{link}</a>",
                f"📢 <b>আমাদের চ্যানেলে যোগ দিন:</b>\n<a href=\"{link}\">{link}</a>",
            ),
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
