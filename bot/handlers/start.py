"""/start and /help command handlers."""

from __future__ import annotations

import logging

from aiogram import Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, URLInputFile

from bot.api_client import api, APIError
from bot.keyboards import main_menu_keyboard, back_to_menu_keyboard

logger = logging.getLogger(__name__)
router = Router(name="start")


async def _send_landing(message: Message) -> None:
    """Build and send the dynamic landing page."""
    tg_id = message.from_user.id  # type: ignore[union-attr]
    username = message.from_user.username  # type: ignore[union-attr]

    # Register / update
    try:
        await api.register_user(tg_id, username or "")
    except APIError as exc:
        logger.error("register_user failed: %s", exc)

    # Fetch dynamic settings
    try:
        s = await api.get_settings()
    except Exception:
        s = {}

    bot_name = s.get("bot_name", "Gmail Bot")
    description = s.get("bot_description", "Welcome! Complete Gmail tasks and earn rewards. 💰")
    channel_link = s.get("news_channel") or s.get("channel_link", "")
    support_user = s.get("support_username", "")
    banner_url = s.get("banner_image_url", "")
    news = s.get("news", "")

    lines = [f"<b>👋 Welcome to {bot_name}!</b>\n"]
    if description:
        lines.append(f"{description}\n")
    if news:
        lines.append(f"📰 <b>Latest News:</b> {news}\n")
    if channel_link:
        lines.append(f"📢 <b>Join our channel:</b> <a href=\"{channel_link}\">Click Here</a>\n")
    if support_user:
        handle = support_user if support_user.startswith("@") else f"@{support_user}"
        lines.append(f"🛟 <b>Support:</b> {handle}\n")
    lines.append("Use the menu below to get started. ⬇️")

    text = "\n".join(lines)

    if banner_url:
        try:
            await message.answer_photo(
                URLInputFile(banner_url),
                caption=text,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            return
        except Exception:
            pass  # fall through to plain text

    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_keyboard())


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await _send_landing(message)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    text = (
        "<b>ℹ️ How to use this bot</b>\n\n"
        "1️⃣ <b>Get Task</b> — receive a Gmail account to complete\n"
        "2️⃣ Complete the account following the instructions\n"
        "3️⃣ <b>Submit</b> the completed account (Normal or 2FA)\n"
        "4️⃣ Wait for admin approval\n"
        "5️⃣ <b>Withdraw</b> your earnings!\n\n"
        "📋 <b>Commands</b>\n"
        "/start — Main menu\n"
        "/help — This help message\n\n"
        "⚠️ <b>Rules</b>\n"
        "• Submit valid accounts only\n"
        "• 3 strikes = 24-hour block\n"
        "• Fraudulent activity = permanent ban"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=main_menu_keyboard())


@router.message(F.text == "ℹ️ Help")
async def btn_help(message: Message) -> None:
    await cmd_help(message)


@router.message(F.text == "📢 Channel")
async def btn_channel(message: Message) -> None:
    try:
        s = await api.get_settings()
        link = s.get("news_channel") or s.get("channel_link", "")
    except Exception:
        link = ""

    if link:
        await message.answer(
            f"📢 <b>Join our channel:</b>\n<a href=\"{link}\">{link}</a>",
            parse_mode="HTML",
            reply_markup=back_to_menu_keyboard(),
        )
    else:
        await message.answer(
            "📢 No channel link configured yet.",
            reply_markup=back_to_menu_keyboard(),
        )


# Back to menu callback handler (shared)
@router.callback_query(F.data == "back_to_menu")
async def cb_back_to_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    await callback.message.answer(  # type: ignore[union-attr]
        "🏠 <b>Main Menu</b>\nChoose an option below:",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
