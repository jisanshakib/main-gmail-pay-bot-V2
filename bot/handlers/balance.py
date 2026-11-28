"""Balance and profile handlers."""

from __future__ import annotations

import logging
from datetime import datetime

from aiogram import Router, F
from aiogram.types import Message

from bot.api_client import api, APIError
from bot.keyboards import back_to_menu_keyboard, main_menu_keyboard

logger = logging.getLogger(__name__)
router = Router(name="balance")


def _fmt_balance(val: float | int | None) -> str:
    """Format a numeric balance nicely."""
    if val is None:
        return "$0.00"
    return f"${float(val):,.2f}"


@router.message(F.text == "💰 Balance")
async def btn_balance(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]

    try:
        data = await api.get_balance(tg_id)
    except APIError as exc:
        await message.answer(f"⚠️ {exc.detail or 'Could not fetch balance.'}")
        return
    except Exception:
        await message.answer("❌ Connection error. Please try again later.")
        return

    main_bal = _fmt_balance(data.get("main_balance"))
    pending_bal = _fmt_balance(data.get("pending_balance"))

    text = (
        "💰 <b>Your Balance</b>\n\n"
        f"💵 <b>Available:</b> {main_bal}\n"
        f"⏳ <b>Pending:</b> {pending_bal}\n\n"
        "<i>Pending balance is credited after admin approval.</i>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=back_to_menu_keyboard())


@router.message(F.text == "👤 Profile")
async def btn_profile(message: Message) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]

    try:
        data = await api.get_user_info(tg_id)
    except APIError as exc:
        await message.answer(f"⚠️ {exc.detail or 'Could not fetch profile.'}")
        return
    except Exception:
        await message.answer("❌ Connection error. Please try again later.")
        return

    username = data.get("username") or "N/A"
    total_completed = data.get("total_completed_gmails", 0)
    total_strikes = data.get("total_strikes", 0)

    # Account age
    created_raw = data.get("created_at")
    if created_raw:
        try:
            created_dt = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
            delta = datetime.now(created_dt.tzinfo) - created_dt
            days = max(delta.days, 0)
            age_str = f"{days} day{'s' if days != 1 else ''}"
        except Exception:
            age_str = "N/A"
    else:
        age_str = "N/A"

    # Strike warning
    strike_line = f"⚠️ Strikes: {total_strikes}/3"
    if total_strikes >= 3:
        blocked_until = data.get("block_until") or data.get("blocked_until")
        if blocked_until:
            strike_line += f"\n🚫 Blocked until: <code>{blocked_until}</code>"

    text = (
        "👤 <b>Your Profile</b>\n\n"
        f"🏷 <b>Username:</b> @{username}\n"
        f"✅ <b>Completed Tasks:</b> {total_completed}\n"
        f"{strike_line}\n"
        f"📅 <b>Account Age:</b> {age_str}"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=back_to_menu_keyboard())
