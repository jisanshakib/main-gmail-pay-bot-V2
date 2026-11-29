"""
Localized Task assignment (persistent recovery Gmail + generated credentials) and submission flow with FSM.
- Clean generated Gmail task card (no manual email prompt or Cancel button clutter).
- Inline confirmation button ('✅ সবকিছু ঠিক থাকলে কনফার্ম করুন' / '✅ Confirm If Everything Is Ready')
  leading to a certainty confirmation step showing the Gmail and reward in both USD ($) & BDT (৳),
  plus a clear 5-strike auto-ban warning at the bottom.
- Single editable task message: every step edits the SAME task panel in place (safe against
  'message is not modified' or expired-message edit failures).
- Auto-delete on completion: once submitted, the task panel is deleted automatically and ONE
  standalone confirmation message is sent confirming receipt for that specific Gmail address.
- Guaranteed user feedback: never swallows errors silently or passes non-coroutine Aiogram
  TelegramMethod objects directly into asyncio.create_task / asyncio.gather.
"""

from __future__ import annotations

import asyncio
import html
import inspect
import logging
from typing import Any, Awaitable, Optional

from aiogram import Bot, Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import InlineKeyboardMarkup, Message, CallbackQuery

from bot.api_client import api, APIError
from bot.i18n import (
    BTN_GET_TASK,
    format_rate,
    format_usd_bdt,
    get_user_lang,
    parse_bdt_rate,
    tr,
)
from bot.keyboards import (
    main_menu_keyboard,
    submission_type_keyboard,
    task_final_confirm_keyboard,
    task_ready_confirm_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="tasks")

_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
_BG_TASKS: set[asyncio.Task] = set()


def _spawn_bg(awaitable: Awaitable[Any]) -> asyncio.Task:
    """Offload non-blocking secondary side effects via asyncio.create_task.
    Safely wraps non-coroutine awaitables (such as Aiogram 3 TelegramMethod objects)
    in a true coroutine so asyncio.create_task never raises TypeError."""
    if inspect.iscoroutine(awaitable):
        coro = awaitable
    else:
        async def _wrap() -> Any:
            return await awaitable
        coro = _wrap()

    task = asyncio.create_task(coro)
    _BG_TASKS.add(task)

    def _done(t: asyncio.Task) -> None:
        _BG_TASKS.discard(t)
        try:
            exc = t.exception()
            if exc is not None:
                logger.debug("Background task ignored error: %s", exc)
        except asyncio.CancelledError:
            pass

    task.add_done_callback(_done)
    return task


async def _answer_callback_safe(callback: CallbackQuery) -> None:
    """Acknowledge an inline button click safely without ever raising."""
    try:
        await callback.answer()
    except Exception as exc:
        logger.debug("Callback answer ignored error: %s", exc)


async def _delete_message_safe(bot: Bot, chat_id: int, msg_id: int) -> None:
    try:
        await bot.delete_message(chat_id=chat_id, message_id=msg_id)
    except Exception as exc:
        logger.debug("Could not delete message (chat=%s, msg=%s): %s", chat_id, msg_id, exc)


class SubmissionFSM(StatesGroup):
    choosing_type = State()
    reviewing_task = State()
    waiting_2fa_key = State()
    confirming = State()


def _esc(val: object) -> str:
    return html.escape("" if val is None else str(val))


def _to_bn_digits(val: int | str) -> str:
    return str(val).translate(_BN_DIGITS)


def _safe_float(val, default: float = 0.0) -> float:
    try:
        return float(val) if val not in (None, "") else default
    except (ValueError, TypeError):
        return default


def _safe_strike_limit(settings_map: dict | None, default: int = 5) -> int:
    if not isinstance(settings_map, dict):
        return default
    raw = settings_map.get("strike_limit")
    try:
        n = int(float(raw)) if raw not in (None, "") else default
        return n if n >= 1 else default
    except (ValueError, TypeError):
        return default


async def _fetch_task_settings() -> dict:
    try:
        res = await api.get_settings()
        return res if isinstance(res, dict) else {}
    except Exception:
        return {}


def _strike_warning_note(lang: str, strike_limit: int = 5) -> str:
    bn_limit = _to_bn_digits(strike_limit)
    return tr(
        lang,
        f"⚠️ <b>Warning:</b> Submitting a wrong/invalid email gives 1 strike, and "
        f"{strike_limit} consecutive strikes will automatically ban your account.",
        f"⚠️ <b>সতর্কবার্তা:</b> ১টি ভুল ইমেইল দিলে ১টি স্ট্রাইক পাবেন এবং "
        f"{bn_limit}টি স্ট্রাইক হলে অ্যাকাউন্ট স্বয়ংক্রিয়ভাবে ব্যান হয়ে যাবে।",
    )


def _format_clean_task_card(data: dict, lang: str, strike_limit: int = 5) -> str:
    """Build the clean generated Gmail task card without manual email prompt or Cancel clutter."""
    sub_type = str(data.get("submission_type") or "normal").upper()
    email = _esc(data.get("assigned_email") or data.get("email") or "")
    password = _esc(data.get("assigned_password") or data.get("password") or "")
    recovery = _esc(data.get("recovery_email") or "")

    lines = [
        tr(
            lang,
            f"📋 <b>Gmail Task — {sub_type} Submission</b>\n",
            f"📋 <b>জিমেইল কাজ — {sub_type} সাবমিশন</b>\n",
        ),
        tr(lang, f"📧 <b>Gmail:</b> <code>{email}</code>", f"📧 <b>জিমেইল:</b> <code>{email}</code>"),
        tr(lang, f"🔑 <b>Password:</b> <code>{password}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{password}</code>"),
        tr(lang, f"🔄 <b>Recovery Email:</b> <code>{recovery}</code>", f"🔄 <b>রিকভারি ইমেইল:</b> <code>{recovery}</code>"),
    ]
    if sub_type == "2FA":
        lines.append(
            tr(
                lang,
                "\n🔐 After creating the account with 2FA enabled, send the <b>2FA Secret Key</b> below:",
                "\n🔐 2FA চালু করে অ্যাকাউন্ট তৈরি করার পর নিচে <b>2FA সিক্রেট কী</b> পাঠান:",
            )
        )
    lines.append(f"\n{_strike_warning_note(lang, strike_limit)}")
    return "\n".join(lines)


# ── Single Editable Task Panel Helpers ───────────────────────────────────────

async def _edit_task_panel(
    bot: Optional[Bot],
    state: FSMContext,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    fallback_chat_id: Optional[int] = None,
    callback_message: Optional[Message] = None,
) -> Optional[Message]:
    """Edit the single active task panel in place.
    Safely ignores 'message is not modified' and falls back to sending a new panel ONLY if
    the tracked message no longer exists or is too old to edit."""
    data = await state.get_data()
    chat_id = data.get("task_chat_id")
    msg_id = data.get("task_message_id")

    if not chat_id and callback_message is not None:
        chat_id = callback_message.chat.id
        msg_id = callback_message.message_id
    if not chat_id:
        chat_id = fallback_chat_id

    if bot is not None and chat_id and msg_id:
        try:
            edited = await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup,
            )
            return edited if isinstance(edited, Message) else None
        except TelegramBadRequest as exc:
            err_lower = str(exc).lower()
            if "message is not modified" in err_lower:
                return None
            logger.debug("Task panel edit fallback (chat=%s, msg=%s): %s", chat_id, msg_id, exc)
        except Exception as exc:
            logger.debug("Task panel edit error (chat=%s, msg=%s): %s", chat_id, msg_id, exc)

    if bot is not None and chat_id:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            reply_markup=reply_markup,
        )
        await state.update_data(task_chat_id=sent.chat.id, task_message_id=sent.message_id)
        return sent
    if callback_message is not None:
        sent = await callback_message.answer(text, parse_mode="HTML", reply_markup=reply_markup)
        await state.update_data(task_chat_id=sent.chat.id, task_message_id=sent.message_id)
        return sent
    return None


async def _delete_task_panel(
    bot: Optional[Bot],
    state: FSMContext,
    callback_message: Optional[Message] = None,
) -> None:
    """Delete the active task panel message cleanly, ignoring Telegram deletion errors."""
    if bot is None:
        return
    data = await state.get_data()
    chat_id = data.get("task_chat_id")
    msg_id = data.get("task_message_id")

    if (not chat_id or not msg_id) and callback_message is not None:
        chat_id = callback_message.chat.id
        msg_id = callback_message.message_id

    if chat_id and msg_id:
        await _delete_message_safe(bot, chat_id, msg_id)


async def _cancel(event: Message | CallbackQuery, state: FSMContext) -> None:
    tg_id = event.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)
    cb_msg = event.message if isinstance(event, CallbackQuery) else None
    bot = event.bot
    if bot is not None:
        await _delete_task_panel(bot, state, callback_message=cb_msg)
    await state.clear()
    target = event if isinstance(event, Message) else event.message
    await target.answer(  # type: ignore[union-attr]
        tr(lang, "❌ Operation cancelled. Returning to menu.", "❌ বাতিল করা হয়েছে। মূল মেনুতে ফিরে যাওয়া হচ্ছে।"),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── "Get Task" button ──────────────────────────────────────────────────────

@router.message(StateFilter("*"), F.text.in_(BTN_GET_TASK))
async def btn_get_task(message: Message, state: FSMContext) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = "en"

    try:
        # Offload cleanup of any abandoned prior task panel without blocking the new task
        try:
            prev_data = await state.get_data()
            prev_chat = prev_data.get("task_chat_id")
            prev_msg = prev_data.get("task_message_id")
            if message.bot is not None and prev_chat and prev_msg:
                _spawn_bg(_delete_message_safe(message.bot, prev_chat, prev_msg))
        except Exception as exc:
            logger.debug("Prior task cleanup skipped for %s: %s", tg_id, exc)
        await state.clear()

        # Run independent async reads concurrently: short-TTL lang/settings + always-live assign_task
        # NOTE: Never pass Aiogram TelegramMethod (message.answer) into asyncio.gather!
        lang_res, settings_res, task_res = await asyncio.gather(
            get_user_lang(tg_id),
            _fetch_task_settings(),
            api.assign_task(tg_id),
            return_exceptions=True,
        )

        lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
        bot_settings = settings_res if isinstance(settings_res, dict) else {}
        strike_limit = _safe_strike_limit(bot_settings, 5)

        if isinstance(task_res, APIError):
            error_text = task_res.detail or tr(
                lang,
                "Unable to assign a task right now.",
                "এই মুহূর্তে কাজ দেওয়া যাচ্ছে না।",
            )
            await message.answer(
                f"⚠️ {_esc(error_text)}",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            return

        if isinstance(task_res, BaseException) or not isinstance(task_res, dict):
            if isinstance(task_res, BaseException):
                logger.error("assign_task failed for %s: %s", tg_id, task_res)
            await message.answer(
                tr(
                    lang,
                    "❌ Connection error while fetching a task. Please try again in a moment.",
                    "❌ কাজ আনার সময় সংযোগে সমস্যা হয়েছে। একটু পরে আবার চেষ্টা করুন।",
                ),
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            return

        first_name = str(task_res.get("first_name") or "").strip()
        last_name = str(task_res.get("last_name") or "").strip()
        email = str(task_res.get("email") or "").strip()
        password = str(task_res.get("password") or "").strip()
        recovery = str(task_res.get("recovery_email") or "").strip()

        if not email or not password or not recovery:
            logger.error("Incomplete task payload for %s: %r", tg_id, task_res)
            await message.answer(
                tr(
                    lang,
                    "⚠️ No valid task could be generated right now. Please try again later.",
                    "⚠️ এই মুহূর্তে সঠিক কাজ তৈরি করা যায়নি। পরে আবার চেষ্টা করুন।",
                ),
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            return

        lines = [tr(lang, "📋 <b>New Gmail Creation Task</b>\n", "📋 <b>নতুন জিমেইল তৈরির কাজ</b>\n")]
        if first_name or last_name:
            full_name = f"{first_name} {last_name}".strip()
            lines.append(
                tr(
                    lang,
                    f"👤 <b>Name:</b> <code>{_esc(full_name)}</code>",
                    f"👤 <b>নাম:</b> <code>{_esc(full_name)}</code>",
                )
            )
        lines.extend([
            tr(lang, f"📧 <b>Gmail:</b> <code>{_esc(email)}</code>", f"📧 <b>জিমেইল:</b> <code>{_esc(email)}</code>"),
            tr(lang, f"🔑 <b>Password:</b> <code>{_esc(password)}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{_esc(password)}</code>"),
            tr(
                lang,
                f"🔄 <b>Recovery Email:</b> <code>{_esc(recovery)}</code>\n",
                f"🔄 <b>রিকভারি ইমেইল:</b> <code>{_esc(recovery)}</code>\n",
            ),
            tr(
                lang,
                "Choose submission type below (tap any <code>code</code> to copy):",
                "নিচ থেকে সাবমিশনের ধরন বেছে নিন (কপি করতে <code>কোড</code>-এ ট্যাপ করুন):",
            ),
            f"\n{_strike_warning_note(lang, strike_limit)}",
        ])

        # Send ONE single editable task panel directly (no silent gather failures, no extra edit round-trip)
        sent = await message.answer(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=submission_type_keyboard(lang),
        )
        await state.update_data(
            task_chat_id=sent.chat.id,
            task_message_id=sent.message_id,
            assigned_email=email,
            assigned_password=password,
            email=email,
            password=password,
            recovery_email=recovery,
        )
        await state.set_state(SubmissionFSM.choosing_type)

    except Exception as exc:
        logger.exception("Unexpected error in btn_get_task for %s: %s", tg_id, exc)
        await state.clear()
        try:
            await message.answer(
                tr(
                    lang,
                    "⚠️ Something went wrong while starting your task. Please tap Get Task again.",
                    "⚠️ কাজ শুরু করতে সমস্যা হয়েছে। অনুগ্রহ করে আবার কাজ নিন ট্যাপ করুন।",
                ),
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
        except Exception:
            pass


# ── Submission type chosen (edits SAME task panel into clean Gmail task card) ─

@router.callback_query(SubmissionFSM.choosing_type, F.data.startswith("submit_type:"))
async def cb_submission_type(callback: CallbackQuery, state: FSMContext) -> None:
    _spawn_bg(_answer_callback_safe(callback))
    sub_type = callback.data.split(":")[1]  # type: ignore[union-attr]

    # Gather independent reads concurrently with safe defaults
    lang_res, settings_res, data_res = await asyncio.gather(
        get_user_lang(callback.from_user.id),
        _fetch_task_settings(),
        state.get_data(),
        return_exceptions=True,
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    bot_settings = settings_res if isinstance(settings_res, dict) else {}
    data = data_res if isinstance(data_res, dict) else {}

    email = data.get("assigned_email") or data.get("email") or ""
    password = data.get("assigned_password") or data.get("password") or ""
    await state.update_data(submission_type=sub_type, email=email, password=password)

    strike_limit = _safe_strike_limit(bot_settings, 5)
    updated_data = {**data, "submission_type": sub_type, "email": email, "password": password}
    card_text = _format_clean_task_card(updated_data, lang, strike_limit=strike_limit)

    if sub_type == "2fa":
        await _edit_task_panel(
            callback.bot,
            state,
            card_text,
            reply_markup=None,
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _edit_task_panel(
            callback.bot,
            state,
            card_text,
            reply_markup=task_ready_confirm_keyboard(lang),
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.set_state(SubmissionFSM.reviewing_task)


# ── Inline "Confirm If Everything Is Ready" -> Certainty & Reward Step ──────

@router.callback_query(SubmissionFSM.reviewing_task, F.data == "sub_ready:confirm")
async def cb_ready_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    _spawn_bg(_answer_callback_safe(callback))
    lang = await get_user_lang(callback.from_user.id)
    await _show_confirmation(callback.bot, state, lang, callback_message=callback.message)  # type: ignore[arg-type]


# ── 2FA key input (edits SAME task panel into Certainty & Reward Step) ──────

@router.message(SubmissionFSM.waiting_2fa_key)
async def fsm_2fa_key(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    key = message.text.strip() if message.text else ""
    if not key:
        settings_res, data_res = await asyncio.gather(
            _fetch_task_settings(), state.get_data(), return_exceptions=True
        )
        bot_settings = settings_res if isinstance(settings_res, dict) else {}
        data = data_res if isinstance(data_res, dict) else {}
        strike_limit = _safe_strike_limit(bot_settings, 5)
        card_text = _format_clean_task_card(data, lang, strike_limit=strike_limit)
        await _edit_task_panel(
            message.bot,
            state,
            f"{card_text}\n\n" + tr(lang, "⚠️ 2FA secret key cannot be empty. Please send it:", "⚠️ 2FA সিক্রেট কী খালি রাখা যাবে না। অনুগ্রহ করে পাঠান:"),
            reply_markup=None,
            fallback_chat_id=message.chat.id,
        )
        return

    await state.update_data(secret_key_2fa=key)
    await _show_confirmation(message.bot, state, lang, fallback_chat_id=message.chat.id)


# ── Confirmation Step: Gmail + Certainty Check + USD & BDT Reward + Warning ─

async def _show_confirmation(
    bot: Optional[Bot],
    state: FSMContext,
    lang: str,
    fallback_chat_id: Optional[int] = None,
    callback_message: Optional[Message] = None,
) -> None:
    data_res, settings_res = await asyncio.gather(
        state.get_data(), _fetch_task_settings(), return_exceptions=True
    )
    data = data_res if isinstance(data_res, dict) else {}
    bot_settings = settings_res if isinstance(settings_res, dict) else {}

    sub_type_raw = str(data.get("submission_type") or "normal").strip().lower()
    sub_type = sub_type_raw.upper()

    bdt_rate = parse_bdt_rate(bot_settings)
    strike_limit = _safe_strike_limit(bot_settings, 5)

    default_reward = 0.50 if sub_type_raw == "2fa" else 0.30
    reward_key = "two_fa_rate" if sub_type_raw == "2fa" else "normal_rate"
    reward_usd = _safe_float(bot_settings.get(reward_key), default_reward)
    reward_display = format_usd_bdt(reward_usd, bdt_rate)
    rate_display = format_rate(bdt_rate)

    email = _esc(data.get("email") or data.get("assigned_email") or "")
    password = _esc(data.get("password") or data.get("assigned_password") or "")
    recovery = _esc(data.get("recovery_email") or "")

    lines = [
        tr(
            lang,
            f"✅ <b>Final Confirmation ({sub_type})</b>\n",
            f"✅ <b>চূড়ান্ত নিশ্চিতকরণ ({sub_type})</b>\n",
        ),
        tr(
            lang,
            "Are you sure this Gmail account is created accurately with the recovery email set?\n",
            "আপনি কি নিশ্চিত যে উপরের রিকভারি ইমেইল দিয়ে এই জিমেইল অ্যাকাউন্টটি সঠিকভাবে তৈরি করা হয়েছে?\n",
        ),
        tr(lang, f"📧 <b>Gmail:</b> <code>{email}</code>", f"📧 <b>জিমেইল:</b> <code>{email}</code>"),
        tr(lang, f"🔑 <b>Password:</b> <code>{password}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{password}</code>"),
    ]
    if recovery:
        lines.append(
            tr(lang, f"🔄 <b>Recovery Email:</b> <code>{recovery}</code>", f"🔄 <b>রিকভারি ইমেইল:</b> <code>{recovery}</code>")
        )
    if data.get("secret_key_2fa"):
        lines.append(
            tr(
                lang,
                f"🔐 <b>2FA Key:</b> <code>{_esc(data['secret_key_2fa'])}</code>",
                f"🔐 <b>2FA কী:</b> <code>{_esc(data['secret_key_2fa'])}</code>",
            )
        )
    lines.extend([
        tr(
            lang,
            f"\n💰 <b>Reward:</b> <b>{reward_display}</b> <i>($1 = {rate_display})</i>",
            f"\n💰 <b>পুরস্কার:</b> <b>{reward_display}</b> <i>($1 = {rate_display})</i>",
        ),
        f"\n{_strike_warning_note(lang, strike_limit)}",
    ])

    await state.update_data(reward_display=reward_display)
    await _edit_task_panel(
        bot,
        state,
        "\n".join(lines),
        reply_markup=task_final_confirm_keyboard(lang, allow_edit_2fa=(sub_type_raw == "2fa")),
        fallback_chat_id=fallback_chat_id,
        callback_message=callback_message,
    )
    await state.set_state(SubmissionFSM.confirming)


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:edit_2fa")
async def cb_edit_2fa_key(callback: CallbackQuery, state: FSMContext) -> None:
    _spawn_bg(_answer_callback_safe(callback))
    lang_res, settings_res, data_res = await asyncio.gather(
        get_user_lang(callback.from_user.id),
        _fetch_task_settings(),
        state.get_data(),
        return_exceptions=True,
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    bot_settings = settings_res if isinstance(settings_res, dict) else {}
    data = data_res if isinstance(data_res, dict) else {}
    strike_limit = _safe_strike_limit(bot_settings, 5)
    card_text = _format_clean_task_card(data, lang, strike_limit=strike_limit)
    await _edit_task_panel(
        callback.bot,
        state,
        card_text,
        reply_markup=None,
        callback_message=callback.message,  # type: ignore[arg-type]
    )
    await state.set_state(SubmissionFSM.waiting_2fa_key)


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:yes")
async def cb_confirm_submit(callback: CallbackQuery, state: FSMContext) -> None:
    _spawn_bg(_answer_callback_safe(callback))
    tg_id = callback.from_user.id
    lang_res, data_res = await asyncio.gather(
        get_user_lang(tg_id), state.get_data(), return_exceptions=True
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    data = data_res if isinstance(data_res, dict) else {}

    submitted_email = str(data.get("email") or data.get("assigned_email") or "").strip()
    submitted_password = str(data.get("password") or data.get("assigned_password") or "").strip()
    sub_type_raw = str(data.get("submission_type") or "normal").strip().lower()
    sub_type_label = sub_type_raw.upper()
    reward_display = str(data.get("reward_display") or "").strip()

    # Disable buttons in place while submitting (dependent step: submit_account MUST succeed first)
    await _edit_task_panel(
        callback.bot,
        state,
        tr(lang, "⏳ Submitting your Gmail account...", "⏳ আপনার জিমেইল অ্যাকাউন্ট সাবমিট করা হচ্ছে..."),
        reply_markup=None,
        callback_message=callback.message,  # type: ignore[arg-type]
    )

    try:
        await api.submit_account(
            telegram_id=tg_id,
            submission_type=sub_type_raw,
            email=submitted_email,
            password=submitted_password,
            recovery_email=data.get("recovery_email"),
            secret_key_2fa=data.get("secret_key_2fa"),
        )
    except APIError as exc:
        await _edit_task_panel(
            callback.bot,
            state,
            tr(
                lang,
                f"❌ Submission failed: {_esc(exc.detail or 'Unknown error')}",
                f"❌ সাবমিশন ব্যর্থ হয়েছে: {_esc(exc.detail or 'অজানা ত্রুটি')}",
            ),
            reply_markup=None,
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.clear()
        return
    except Exception as exc:
        logger.error("submit_account failed for %s: %s", tg_id, exc)
        await _edit_task_panel(
            callback.bot,
            state,
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।"),
            reply_markup=None,
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.clear()
        return

    # 1. Capture panel coordinates & clear FSM state immediately
    chat_id = data.get("task_chat_id") or (callback.message.chat.id if callback.message else tg_id)
    panel_msg_id = data.get("task_message_id") or (callback.message.message_id if callback.message else None)
    await state.clear()

    # 2. Build the ONE separate standalone confirmation message naming the specific Gmail address
    reward_line_en = f"💰 <b>Pending Reward:</b> <b>{reward_display}</b>\n" if reward_display else ""
    reward_line_bn = f"💰 <b>পেন্ডিং পুরস্কার:</b> <b>{reward_display}</b>\n" if reward_display else ""

    confirm_msg = tr(
        lang,
        "✅ <b>Submission Received!</b>\n\n"
        f"📧 <b>Gmail:</b> <code>{_esc(submitted_email)}</code> ({sub_type_label})\n"
        f"{reward_line_en}"
        "📌 <b>Status:</b> Pending admin review\n\n"
        "Your work for this Gmail account has been taken and recorded.\n"
        "You'll be notified and credited once an admin approves it. 🎉\n\n"
        "💡 Tap <b>📋 Get Task</b> anytime to create another Gmail right away!",
        "✅ <b>সাবমিশন গ্রহণ করা হয়েছে!</b>\n\n"
        f"📧 <b>জিমেইল:</b> <code>{_esc(submitted_email)}</code> ({sub_type_label})\n"
        f"{reward_line_bn}"
        "📌 <b>অবস্থা:</b> অ্যাডমিন রিভিউয়ের জন্য পেন্ডিং\n\n"
        "এই জিমেইল অ্যাকাউন্টের জন্য আপনার কাজ সফলভাবে গ্রহণ করা হয়েছে।\n"
        "অ্যাডমিন অনুমোদন করলে আপনাকে জানানো হবে এবং ব্যালেন্স যোগ হবে। 🎉\n\n"
        "💡 অপেক্ষা না করে এখনই <b>📋 কাজ নিন</b> ট্যাপ করে নতুন আরেকটি জিমেইল তৈরি করুন!",
    )

    async def _send_confirmation() -> None:
        if callback.bot is not None:
            await callback.bot.send_message(
                chat_id=chat_id,
                text=confirm_msg,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
        elif callback.message is not None:
            await callback.message.answer(
                confirm_msg,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )

    # Run task panel auto-delete + standalone confirmation message concurrently
    ops: list[Awaitable[Any]] = [_send_confirmation()]
    if callback.bot is not None and chat_id and panel_msg_id:
        ops.append(_delete_message_safe(callback.bot, chat_id, panel_msg_id))
    results = await asyncio.gather(*ops, return_exceptions=True)
    if isinstance(results[0], BaseException):
        logger.error("Failed to send standalone confirmation for %s: %s", tg_id, results[0])


# ── Cancel handler (preserved for other flows / legacy inline buttons) ──────

@router.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    _spawn_bg(_answer_callback_safe(callback))
    await _cancel(callback, state)
