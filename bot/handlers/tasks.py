"""
Localized Task assignment (persistent recovery Gmail + generated credentials) and submission flow with FSM.
- Live USD + BDT earning amounts shown directly inside Normal & 2FA task selection buttons.
- Dynamic bottom Reply Keyboard (ReplyKeyboardMarkup) switches per task step (no inline action buttons
  below the task card), restoring the standard main menu on completion, cancellation, or expiry.
- Cancel ('❌ বাতিল' / '❌ Cancel') available on every pre-submit step only; locked once submitted to admin.
- 10-minute (600s) task expiry enforced via UTC timestamp; expired tasks clear state, restore main menu,
  and show a clear localized expiry notice asking the user to take a new task.
- Single editable task card edited in place, auto-deleted on final submission, followed by ONE standalone
  confirmation message naming the submitted Gmail address and pending USD + BDT reward.
"""

from __future__ import annotations

import asyncio
import html
import inspect
import logging
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Optional

from aiogram import Bot, Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery, ReplyKeyboardMarkup

from bot.api_client import api, APIError
from bot.config import settings
from bot.i18n import (
    BTN_ABOUT_BOT,
    BTN_BALANCE,
    BTN_CHANNEL,
    BTN_GET_TASK,
    BTN_PROFILE,
    BTN_SETTINGS,
    BTN_TASK_CANCEL,
    BTN_TASK_EDIT_2FA,
    BTN_TASK_FINAL_SUBMIT,
    BTN_TASK_READY_CONFIRM,
    BTN_WITHDRAW,
    TASK_2FA_PREFIXES,
    TASK_NORMAL_PREFIXES,
    format_rate,
    format_usd_bdt,
    get_user_lang,
    parse_bdt_rate,
    tr,
)
from bot.keyboards import (
    main_menu_keyboard,
    task_2fa_key_reply_keyboard,
    task_final_confirm_reply_keyboard,
    task_ready_reply_keyboard,
    task_type_reply_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="tasks")

_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
_BG_TASKS: set[asyncio.Task] = set()
# Synchronous per-user in-flight submission lock (eliminates double-tap & Cancel-vs-Submit races)
_submitting_users: set[int] = set()
_MENU_BUTTON_TEXTS = (
    BTN_GET_TASK | BTN_BALANCE | BTN_WITHDRAW | BTN_PROFILE | BTN_CHANNEL | BTN_ABOUT_BOT | BTN_SETTINGS
)


def _task_expiry_seconds() -> int:
    return max(60, int(getattr(settings, "TASK_EXPIRY_SECONDS", 600)))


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
    try:
        await callback.answer()
    except Exception as exc:
        logger.debug("Callback answer ignored error: %s", exc)


async def _delete_message_safe(bot: Optional[Bot], chat_id: Optional[int], msg_id: Optional[int]) -> None:
    if bot is None or not chat_id or not msg_id:
        return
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


def _compute_reward_strings(bot_settings: dict | None) -> tuple[str, str, float]:
    """Return (normal_reward_usd_bdt, two_fa_reward_usd_bdt, bdt_rate) from active settings."""
    cfg = bot_settings if isinstance(bot_settings, dict) else {}
    bdt_rate = parse_bdt_rate(cfg)
    normal_usd = _safe_float(cfg.get("normal_rate"), 0.30)
    two_fa_usd = _safe_float(cfg.get("two_fa_rate"), 0.50)
    return format_usd_bdt(normal_usd, bdt_rate), format_usd_bdt(two_fa_usd, bdt_rate), bdt_rate


def _strike_warning_note(lang: str, strike_limit: int = 5) -> str:
    bn_limit = _to_bn_digits(strike_limit)
    return tr(
        lang,
        f"⚠️ <b>Warning:</b> Submitting a wrong/invalid email gives 1 strike, and "
        f"{strike_limit} consecutive strikes will automatically ban your account.",
        f"⚠️ <b>সতর্কবার্তা:</b> ১টি ভুল ইমেইল দিলে ১টি স্ট্রাইক পাবেন এবং "
        f"{bn_limit}টি স্ট্রাইক হলে অ্যাকাউন্ট স্বয়ংক্রিয়ভাবে ব্যান হয়ে যাবে।",
    )


def _expiry_hint_line(lang: str) -> str:
    mins = max(1, _task_expiry_seconds() // 60)
    return tr(
        lang,
        f"⏳ <i>This task expires automatically after {mins} minutes of inactivity.</i>",
        f"⏳ <i>এই টাস্কটি {_to_bn_digits(mins)} মিনিট পর স্বয়ংক্রিয়ভাবে এক্সপায়ার হয়ে যাবে।</i>",
    )


def _format_wait_duration(remaining_seconds: int, lang: str) -> str:
    """Format exact remaining wait time in minutes & seconds (localized for EN & BN)."""
    total = max(1, int(remaining_seconds))
    mins, secs = divmod(total, 60)
    if lang == "bn":
        parts = []
        if mins > 0:
            parts.append(f"{_to_bn_digits(mins)} মিনিট")
        if secs > 0 or not parts:
            parts.append(f"{_to_bn_digits(secs)} সেকেন্ড")
        return " ".join(parts)
    parts = []
    if mins > 0:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    if secs > 0 or not parts:
        parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    return " ".join(parts)


def _is_submission_rate_limit_error(err: APIError) -> bool:
    return err.status == 429 or (isinstance(err.data, dict) and err.data.get("code") == "submission_rate_limit")


def _format_rate_limit_notice(err: APIError, lang: str) -> str:
    """Build exact localized Bangla/English rate-limit wait message showing live remaining time."""
    info = err.data if isinstance(err.data, dict) else {}
    rem_sec = int(info.get("remaining_seconds") or 60)
    win_min = int(info.get("window_minutes") or 7)
    max_subs = int(info.get("max_submissions") or 2)
    wait_str = _format_wait_duration(rem_sec, lang)

    return tr(
        lang,
        "⏳ <b>Submission Rate Limit Reached</b>\n\n"
        f"You can submit up to <b>{max_subs}</b> Gmails every <b>{win_min} minute{'s' if win_min != 1 else ''}</b>.\n"
        f"🕒 Please wait <b>{wait_str}</b> before starting or submitting your next Gmail.",
        "⏳ <b>সাবমিশন লিমিট পূর্ণ হয়েছে</b>\n\n"
        f"প্রতি <b>{_to_bn_digits(win_min)} মিনিটে</b> সর্বোচ্চ <b>{_to_bn_digits(max_subs)}টি</b> জিমেইল সাবমিট করা যায়।\n"
        f"🕒 পরবর্তী জিমেইল কাজের জন্য অনুগ্রহ করে <b>{wait_str}</b> অপেক্ষা করুন।",
    )


def _is_task_expired(data: dict) -> bool:
    """Return True if the active task was assigned more than TASK_EXPIRY_SECONDS (600s) ago."""
    ttl = _task_expiry_seconds()
    ts = data.get("task_assigned_ts")
    if ts is not None:
        try:
            return (time.time() - float(ts)) > ttl
        except (ValueError, TypeError):
            pass
    iso = data.get("task_assigned_at")
    if iso:
        try:
            dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - dt).total_seconds() > ttl
        except Exception:
            pass
    return False


def _format_clean_task_card(data: dict, lang: str, strike_limit: int = 5) -> str:
    """Build the clean generated Gmail task card (edited in place — zero inline action clutter)."""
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
                "\n🔐 After creating the account with 2FA enabled, send the <b>2FA Secret Key</b> in chat:",
                "\n🔐 2FA চালু করে অ্যাকাউন্ট তৈরি করার পর চ্যাটে <b>2FA সিক্রেট কী</b> পাঠান:",
            )
        )
    lines.append(f"\n{_strike_warning_note(lang, strike_limit)}")
    return "\n".join(lines)


# ── Single Editable Task Panel & Dynamic Bottom Keyboard Helpers ─────────────

async def _edit_task_panel(
    bot: Optional[Bot],
    state: FSMContext,
    text: str,
    fallback_chat_id: Optional[int] = None,
    *,
    data: Optional[dict] = None,
) -> Optional[Message]:
    """Edit the single active task panel in place (no inline buttons).
    Safely ignores 'message is not modified' and falls back to sending only if the panel vanished."""
    state_data = data if isinstance(data, dict) else await state.get_data()
    chat_id = state_data.get("task_chat_id") or fallback_chat_id
    msg_id = state_data.get("task_message_id")

    if bot is not None and chat_id and msg_id:
        try:
            edited = await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=text,
                parse_mode="HTML",
                reply_markup=None,
            )
            return edited if isinstance(edited, Message) else None
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return None
            logger.debug("Task panel edit fallback (chat=%s, msg=%s): %s", chat_id, msg_id, exc)
        except Exception as exc:
            logger.debug("Task panel edit error (chat=%s, msg=%s): %s", chat_id, msg_id, exc)

    if bot is not None and chat_id:
        sent = await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML")
        await state.update_data(task_chat_id=sent.chat.id, task_message_id=sent.message_id)
        return sent
    return None


async def _update_bottom_keyboard(
    message: Message,
    state: FSMContext,
    prompt_text: str,
    reply_markup: ReplyKeyboardMarkup,
    *,
    data: Optional[dict] = None,
) -> None:
    """Switch the dynamic bottom Reply Keyboard cleanly while deleting any prior transient prompt."""
    state_data = data if isinstance(data, dict) else await state.get_data()
    old_prompt_id = state_data.get("step_prompt_msg_id")
    chat_id = state_data.get("task_chat_id") or message.chat.id

    sent = await message.answer(prompt_text, parse_mode="HTML", reply_markup=reply_markup)
    await state.update_data(step_prompt_msg_id=sent.message_id)

    if message.bot is not None and old_prompt_id and old_prompt_id != sent.message_id:
        _spawn_bg(_delete_message_safe(message.bot, chat_id, old_prompt_id))


async def _cleanup_active_task_messages(bot: Optional[Bot], data: dict, fallback_chat_id: Optional[int] = None) -> None:
    """Delete both the active task panel and any transient bottom-keyboard prompt cleanly."""
    chat_id = data.get("task_chat_id") or fallback_chat_id
    ops = []
    if data.get("task_message_id"):
        ops.append(_delete_message_safe(bot, chat_id, data.get("task_message_id")))
    if data.get("step_prompt_msg_id"):
        ops.append(_delete_message_safe(bot, chat_id, data.get("step_prompt_msg_id")))
    if ops:
        await asyncio.gather(*ops, return_exceptions=True)


async def _handle_expired_task(message: Message, state: FSMContext, lang: str, *, data: Optional[dict] = None) -> None:
    """Expire an inactive task (>10 minutes), clear state, restore main menu immediately, and clean up messages in background."""
    state_data = data if isinstance(data, dict) else await state.get_data()
    await state.clear()
    _spawn_bg(_cleanup_active_task_messages(message.bot, state_data, fallback_chat_id=message.chat.id))
    await message.answer(
        tr(
            lang,
            "⏰ <b>This task has expired. Please get a new task to continue.</b>",
            "⏰ <b>এই টাস্কটি এক্সপায়ার হয়ে গেছে। অনুগ্রহ করে নতুন টাস্ক নিয়ে করুন।</b>",
        ),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── 1. "Get Task" button (always starts a fresh task cleanly) ───────────────

@router.message(StateFilter("*"), F.text.in_(BTN_GET_TASK))
async def btn_get_task(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = "en"

    if tg_id in _submitting_users:
        return

    try:
        # Clean up any abandoned prior task panel & prompt without blocking the new task
        try:
            prev_data = await state.get_data()
            if prev_data.get("is_submitting"):
                return
            prev_chat = prev_data.get("task_chat_id") or message.chat.id
            if message.bot is not None:
                if prev_data.get("task_message_id"):
                    _spawn_bg(_delete_message_safe(message.bot, prev_chat, prev_data["task_message_id"]))
                if prev_data.get("step_prompt_msg_id"):
                    _spawn_bg(_delete_message_safe(message.bot, prev_chat, prev_data["step_prompt_msg_id"]))
        except Exception as exc:
            logger.debug("Prior task cleanup skipped for %s: %s", tg_id, exc)
        await state.clear()

        # Run independent async reads concurrently; reuse middleware bot_settings when already fetched
        if isinstance(bot_settings, dict):
            lang_res, task_res = await asyncio.gather(
                get_user_lang(tg_id),
                api.assign_task(tg_id),
                return_exceptions=True,
            )
            settings_res: object = bot_settings
        else:
            lang_res, settings_res, task_res = await asyncio.gather(
                get_user_lang(tg_id),
                _fetch_task_settings(),
                api.assign_task(tg_id),
                return_exceptions=True,
            )

        lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
        cfg_settings = settings_res if isinstance(settings_res, dict) else {}
        strike_limit = _safe_strike_limit(cfg_settings, 5)
        normal_reward_str, two_fa_reward_str, _bdt_rate = _compute_reward_strings(cfg_settings)

        if isinstance(task_res, APIError):
            if _is_submission_rate_limit_error(task_res):
                await message.answer(
                    _format_rate_limit_notice(task_res, lang),
                    parse_mode="HTML",
                    reply_markup=main_menu_keyboard(lang),
                )
                return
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
        assigned_at = str(task_res.get("assigned_at") or datetime.now(timezone.utc).isoformat())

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
                "👇 Select <b>Normal Task</b> or <b>2FA Task</b> from the bottom menu (tap any <code>code</code> to copy):",
                "👇 নিচের মেনু থেকে <b>Normal কাজ</b> বা <b>2FA কাজ</b> বেছে নিন (কপি করতে <code>কোড</code>-এ ট্যাপ করুন):",
            ),
            f"\n{_strike_warning_note(lang, strike_limit)}",
            _expiry_hint_line(lang),
        ])

        # Send ONE single editable task card + switch the bottom Reply Keyboard to Normal/2FA (with live earnings) + Cancel
        sent = await message.answer(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=task_type_reply_keyboard(lang, normal_reward_str, two_fa_reward_str),
        )
        await state.update_data(
            task_chat_id=sent.chat.id,
            task_message_id=sent.message_id,
            step_prompt_msg_id=None,
            task_assigned_ts=time.time(),
            task_assigned_at=assigned_at,
            assigned_email=email,
            assigned_password=password,
            email=email,
            password=password,
            recovery_email=recovery,
            is_submitting=False,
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


# ── 2. Cancel button across ALL pre-submit task steps (locked once submitted) ─

@router.message(StateFilter(SubmissionFSM), F.text.in_(BTN_TASK_CANCEL))
async def msg_task_cancel(message: Message, state: FSMContext) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    if tg_id in _submitting_users:
        lang = await get_user_lang(tg_id)
        await message.answer(
            tr(
                lang,
                "ℹ️ This task is already being submitted and can no longer be cancelled.",
                "ℹ️ এই টাস্কটি ইতিমধ্যে সাবমিট করা হচ্ছে, তাই বাতিল করা যাবে না।",
            ),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(lang),
        )
        return

    lang_res, data_res = await asyncio.gather(
        get_user_lang(tg_id), state.get_data(), return_exceptions=True
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    data = data_res if isinstance(data_res, dict) else {}

    if data.get("is_submitting") or tg_id in _submitting_users:
        await message.answer(
            tr(
                lang,
                "ℹ️ This task is already being submitted and can no longer be cancelled.",
                "ℹ️ এই টাস্কটি ইতিমধ্যে সাবমিট করা হচ্ছে, তাই বাতিল করা যাবে না।",
            ),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(lang),
        )
        return

    await state.clear()
    _spawn_bg(_cleanup_active_task_messages(message.bot, data, fallback_chat_id=message.chat.id))
    await message.answer(
        tr(lang, "❌ Task cancelled. Returned to main menu.", "❌ কাজ বাতিল করা হয়েছে। মূল মেনুতে ফিরে যাওয়া হয়েছে।"),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── 3. Step 1 -> Step 2: Normal or 2FA chosen via bottom Reply Keyboard ─────

@router.message(SubmissionFSM.choosing_type)
async def msg_choose_submission_type(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    text = (message.text or "").strip()

    if isinstance(bot_settings, dict):
        lang_res, data_res = await asyncio.gather(
            get_user_lang(tg_id),
            state.get_data(),
            return_exceptions=True,
        )
        settings_res: object = bot_settings
    else:
        lang_res, settings_res, data_res = await asyncio.gather(
            get_user_lang(tg_id),
            _fetch_task_settings(),
            state.get_data(),
            return_exceptions=True,
        )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    cfg_settings = settings_res if isinstance(settings_res, dict) else {}
    data = data_res if isinstance(data_res, dict) else {}

    if _is_task_expired(data):
        await _handle_expired_task(message, state, lang, data=data)
        return

    if text.startswith(TASK_NORMAL_PREFIXES):
        sub_type = "normal"
    elif text.startswith(TASK_2FA_PREFIXES):
        sub_type = "2fa"
    else:
        normal_str, two_fa_str, _ = _compute_reward_strings(cfg_settings)
        await _update_bottom_keyboard(
            message,
            state,
            tr(
                lang,
                "👇 Please choose <b>Normal Task</b>, <b>2FA Task</b>, or <b>Cancel</b> from the bottom menu:",
                "👇 অনুগ্রহ করে নিচের মেনু থেকে <b>Normal কাজ</b>, <b>2FA কাজ</b>, অথবা <b>বাতিল</b> বেছে নিন:",
            ),
            task_type_reply_keyboard(lang, normal_str, two_fa_str),
            data=data,
        )
        return

    email = data.get("assigned_email") or data.get("email") or ""
    password = data.get("assigned_password") or data.get("password") or ""
    await state.update_data(submission_type=sub_type, email=email, password=password)

    strike_limit = _safe_strike_limit(cfg_settings, 5)
    updated_data = {**data, "submission_type": sub_type, "email": email, "password": password}
    card_text = _format_clean_task_card(updated_data, lang, strike_limit=strike_limit)

    if sub_type == "2fa":
        prompt_text = tr(
            lang,
            "🔐 Send your <b>2FA Secret Key</b> now (or tap <b>❌ Cancel</b> below):",
            "🔐 এখন আপনার <b>2FA সিক্রেট কী</b> পাঠান (অথবা নিচে <b>❌ বাতিল</b> ট্যাপ করুন):",
        )
        next_markup = task_2fa_key_reply_keyboard(lang)
        next_state = SubmissionFSM.waiting_2fa_key
    else:
        prompt_text = tr(
            lang,
            "👇 Once the Gmail account is ready, tap <b>✅ Confirm If Everything Is Ready</b> below:",
            "👇 জিমেইল অ্যাকাউন্ট তৈরি শেষ হলে নিচে <b>✅ সবকিছু ঠিক থাকলে কনফার্ম করুন</b> ট্যাপ করুন:",
        )
        next_markup = task_ready_reply_keyboard(lang)
        next_state = SubmissionFSM.reviewing_task

    # Run panel edit and bottom keyboard switch concurrently to halve Telegram round-trip latency
    await asyncio.gather(
        _edit_task_panel(message.bot, state, card_text, fallback_chat_id=message.chat.id, data=updated_data),
        _update_bottom_keyboard(message, state, prompt_text, next_markup, data=updated_data),
    )
    await state.set_state(next_state)


# ── 4. Step 2 Normal -> Step 3: "Confirm If Everything Is Ready" ─────────────

@router.message(SubmissionFSM.reviewing_task)
async def msg_ready_confirm(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    text = (message.text or "").strip()

    lang_res, data_res = await asyncio.gather(
        get_user_lang(tg_id), state.get_data(), return_exceptions=True
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    data = data_res if isinstance(data_res, dict) else {}

    if _is_task_expired(data):
        await _handle_expired_task(message, state, lang, data=data)
        return

    if text not in BTN_TASK_READY_CONFIRM:
        await _update_bottom_keyboard(
            message,
            state,
            tr(
                lang,
                "👇 Tap <b>✅ Confirm If Everything Is Ready</b> or <b>❌ Cancel</b> from the bottom menu:",
                "👇 নিচের মেনু থেকে <b>✅ সবকিছু ঠিক থাকলে কনফার্ম করুন</b> অথবা <b>❌ বাতিল</b> ট্যাপ করুন:",
            ),
            task_ready_reply_keyboard(lang),
            data=data,
        )
        return

    await _show_confirmation(message, state, lang, data=data, bot_settings=bot_settings)


# ── 5. Step 2 2FA -> Step 3: 2FA secret key input ───────────────────────────

@router.message(SubmissionFSM.waiting_2fa_key)
async def fsm_2fa_key(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang_res, data_res = await asyncio.gather(
        get_user_lang(tg_id), state.get_data(), return_exceptions=True
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    data = data_res if isinstance(data_res, dict) else {}

    if _is_task_expired(data):
        await _handle_expired_task(message, state, lang, data=data)
        return

    key = (message.text or "").strip()
    if not key or key in _MENU_BUTTON_TEXTS:
        await _update_bottom_keyboard(
            message,
            state,
            tr(
                lang,
                "⚠️ Please send a valid <b>2FA Secret Key</b> (or tap ❌ Cancel):",
                "⚠️ অনুগ্রহ করে সঠিক <b>2FA সিক্রেট কী</b> পাঠান (অথবা ❌ বাতিল ট্যাপ করুন):",
            ),
            task_2fa_key_reply_keyboard(lang),
            data=data,
        )
        return

    await state.update_data(secret_key_2fa=key)
    await _show_confirmation(
        message, state, lang, data={**data, "secret_key_2fa": key}, bot_settings=bot_settings
    )


# ── 6. Confirmation Step: Gmail + Certainty + USD & BDT Reward + Warning ────

async def _show_confirmation(
    message: Message,
    state: FSMContext,
    lang: str,
    *,
    data: Optional[dict] = None,
    bot_settings: Optional[dict] = None,
) -> None:
    if isinstance(data, dict) and isinstance(bot_settings, dict):
        cfg_settings = bot_settings
    elif isinstance(data, dict):
        cfg_settings = await _fetch_task_settings()
    elif isinstance(bot_settings, dict):
        data = await state.get_data()
        cfg_settings = bot_settings
    else:
        data_res, settings_res = await asyncio.gather(
            state.get_data(), _fetch_task_settings(), return_exceptions=True
        )
        data = data_res if isinstance(data_res, dict) else {}
        cfg_settings = settings_res if isinstance(settings_res, dict) else {}

    sub_type_raw = str(data.get("submission_type") or "normal").strip().lower()
    sub_type = sub_type_raw.upper()

    bdt_rate = parse_bdt_rate(cfg_settings)
    strike_limit = _safe_strike_limit(cfg_settings, 5)

    default_reward = 0.50 if sub_type_raw == "2fa" else 0.30
    reward_key = "two_fa_rate" if sub_type_raw == "2fa" else "normal_rate"
    reward_usd = _safe_float(cfg_settings.get(reward_key), default_reward)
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
    await asyncio.gather(
        _edit_task_panel(message.bot, state, "\n".join(lines), fallback_chat_id=message.chat.id, data=data),
        _update_bottom_keyboard(
            message,
            state,
            tr(
                lang,
                "👇 Tap <b>✅ Confirm &amp; Submit</b> below to send to admin (or <b>❌ Cancel</b>):",
                "👇 অ্যাডমিনের কাছে পাঠাতে নিচে <b>✅ নিশ্চিত ও সাবমিট করুন</b> ট্যাপ করুন (অথবা <b>❌ বাতিল</b>):",
            ),
            task_final_confirm_reply_keyboard(lang, allow_edit_2fa=(sub_type_raw == "2fa")),
            data=data,
        ),
    )
    await state.set_state(SubmissionFSM.confirming)


# ── 7. Final Submit / Edit 2FA Key via bottom Reply Keyboard ────────────────

@router.message(SubmissionFSM.confirming)
async def msg_confirm_or_edit(
    message: Message,
    state: FSMContext,
    bot_settings: dict | None = None,
) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    text = (message.text or "").strip()

    # Synchronous lock check BEFORE any await prevents double-tap race conditions
    if text in BTN_TASK_FINAL_SUBMIT and tg_id in _submitting_users:
        return

    lang_res, data_res = await asyncio.gather(
        get_user_lang(tg_id), state.get_data(), return_exceptions=True
    )
    lang = lang_res if isinstance(lang_res, str) and lang_res in ("en", "bn") else "en"
    data = data_res if isinstance(data_res, dict) else {}

    if _is_task_expired(data):
        await _handle_expired_task(message, state, lang, data=data)
        return

    sub_type_raw = str(data.get("submission_type") or "normal").strip().lower()

    if sub_type_raw == "2fa" and text in BTN_TASK_EDIT_2FA:
        cfg_settings = bot_settings if isinstance(bot_settings, dict) else await _fetch_task_settings()
        strike_limit = _safe_strike_limit(cfg_settings, 5)
        card_text = _format_clean_task_card(data, lang, strike_limit=strike_limit)
        await asyncio.gather(
            _edit_task_panel(message.bot, state, card_text, fallback_chat_id=message.chat.id, data=data),
            _update_bottom_keyboard(
                message,
                state,
                tr(
                    lang,
                    "🔐 Send the new <b>2FA Secret Key</b> now (or tap <b>❌ Cancel</b>):",
                    "🔐 এখন নতুন <b>2FA সিক্রেট কী</b> পাঠান (অথবা <b>❌ বাতিল</b> ট্যাপ করুন):",
                ),
                task_2fa_key_reply_keyboard(lang),
                data=data,
            ),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
        return

    if text not in BTN_TASK_FINAL_SUBMIT:
        await _update_bottom_keyboard(
            message,
            state,
            tr(
                lang,
                "👇 Please tap <b>✅ Confirm &amp; Submit</b> or <b>❌ Cancel</b> from the bottom menu:",
                "👇 অনুগ্রহ করে নিচের মেনু থেকে <b>✅ নিশ্চিত ও সাবমিট করুন</b> অথবা <b>❌ বাতিল</b> ট্যাপ করুন:",
            ),
            task_final_confirm_reply_keyboard(lang, allow_edit_2fa=(sub_type_raw == "2fa")),
            data=data,
        )
        return

    if tg_id in _submitting_users or data.get("is_submitting"):
        return

    # Lock submission synchronously + in FSM so Cancel cannot abort an in-flight submit
    _submitting_users.add(tg_id)
    try:
        await state.update_data(is_submitting=True)

        submitted_email = str(data.get("email") or data.get("assigned_email") or "").strip()
        submitted_password = str(data.get("password") or data.get("assigned_password") or "").strip()
        sub_type_label = sub_type_raw.upper()
        reward_display = str(data.get("reward_display") or "").strip()
        assigned_at = data.get("task_assigned_at")

        # Update card status in background while immediately calling backend submit_account
        _spawn_bg(
            _edit_task_panel(
                message.bot,
                state,
                tr(lang, "⏳ Submitting your Gmail account...", "⏳ আপনার জিমেইল অ্যাকাউন্ট সাবমিট করা হচ্ছে..."),
                fallback_chat_id=message.chat.id,
                data=data,
            )
        )

        try:
            await api.submit_account(
                telegram_id=tg_id,
                submission_type=sub_type_raw,
                email=submitted_email,
                password=submitted_password,
                recovery_email=data.get("recovery_email"),
                secret_key_2fa=data.get("secret_key_2fa"),
                assigned_at=str(assigned_at) if assigned_at else None,
            )
        except APIError as exc:
            if exc.status == 410 or "expired" in (exc.detail or "").lower():
                await _handle_expired_task(message, state, lang, data=data)
                return
            if _is_submission_rate_limit_error(exc):
                await state.clear()
                _spawn_bg(_cleanup_active_task_messages(message.bot, data, fallback_chat_id=message.chat.id))
                await message.answer(
                    _format_rate_limit_notice(exc, lang),
                    parse_mode="HTML",
                    reply_markup=main_menu_keyboard(lang),
                )
                return
            await state.clear()
            _spawn_bg(_cleanup_active_task_messages(message.bot, data, fallback_chat_id=message.chat.id))
            await message.answer(
                tr(
                    lang,
                    f"❌ Submission failed: {_esc(exc.detail or 'Unknown error')}",
                    f"❌ সাবমিশন ব্যর্থ হয়েছে: {_esc(exc.detail or 'অজানা ত্রুটি')}",
                ),
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            return
        except Exception as exc:
            logger.error("submit_account failed for %s: %s", tg_id, exc)
            await state.clear()
            _spawn_bg(_cleanup_active_task_messages(message.bot, data, fallback_chat_id=message.chat.id))
            await message.answer(
                tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।"),
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            return

        # 1. Clear FSM state immediately (submitted task is now locked — cannot be cancelled)
        chat_id = data.get("task_chat_id") or message.chat.id
        await state.clear()

        # 2. Build ONE separate standalone confirmation message naming the specific Gmail + reward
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

        # Offload task card & prompt deletion so user receives confirmation with zero delay
        _spawn_bg(_cleanup_active_task_messages(message.bot, data, fallback_chat_id=chat_id))
        if message.bot is not None:
            await message.bot.send_message(
                chat_id=chat_id,
                text=confirm_msg,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
        else:
            await message.answer(
                confirm_msg,
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
    finally:
        _submitting_users.discard(tg_id)


# ── 8. Cancel pressed outside active task (submitted tasks cannot be cancelled)

@router.message(F.text.in_(BTN_TASK_CANCEL))
async def msg_cancel_outside_task(message: Message, state: FSMContext) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)
    await state.clear()
    await message.answer(
        tr(
            lang,
            "ℹ️ No active task to cancel. Submitted tasks cannot be cancelled.",
            "ℹ️ বাতিল করার মতো কোনো চলমান টাস্ক নেই। সাবমিট করা টাস্ক বাতিল করা যায় না।",
        ),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── 9. Legacy inline callback safety net (for old pre-update messages) ──────

@router.callback_query(F.data == "cancel")
async def cb_cancel_legacy(callback: CallbackQuery, state: FSMContext) -> None:
    _spawn_bg(_answer_callback_safe(callback))
    tg_id = callback.from_user.id
    lang = await get_user_lang(tg_id)
    data = await state.get_data()
    await state.clear()
    _spawn_bg(
        _cleanup_active_task_messages(
            callback.bot,
            data,
            fallback_chat_id=callback.message.chat.id if callback.message else tg_id,
        )
    )
    if callback.message is not None:
        await callback.message.answer(
            tr(lang, "❌ Operation cancelled. Returned to main menu.", "❌ বাতিল করা হয়েছে। মূল মেনুতে ফিরে যাওয়া হয়েছে।"),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(lang),
        )
