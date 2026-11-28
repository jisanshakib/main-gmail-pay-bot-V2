"""
Localized Task assignment (persistent recovery Gmail + generated credentials) and submission flow with FSM.
- Single editable task message: every step edits the SAME task panel in place (safe against
  'message is not modified' or expired-message edit failures).
- Auto-delete on completion: once submitted, the task panel is deleted automatically and ONE
  standalone confirmation message is sent confirming receipt for that specific Gmail address.
"""

from __future__ import annotations

import html
import logging
from typing import Optional

from aiogram import Bot, Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import InlineKeyboardMarkup, Message, CallbackQuery

from bot.api_client import api, APIError
from bot.i18n import BTN_GET_TASK, get_user_lang, tr
from bot.keyboards import (
    cancel_keyboard,
    confirm_keyboard,
    main_menu_keyboard,
    submission_type_keyboard,
    use_assigned_credentials_keyboard,
    use_assigned_password_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="tasks")


class SubmissionFSM(StatesGroup):
    choosing_type = State()
    waiting_email = State()
    waiting_password = State()
    waiting_2fa_key = State()
    confirming = State()


def _esc(val: object) -> str:
    return html.escape("" if val is None else str(val))


# ── Single Editable Task Panel Helpers ───────────────────────────────────────

async def _edit_task_panel(
    bot: Bot,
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

    if chat_id and msg_id:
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

    if chat_id:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            reply_markup=reply_markup,
        )
        await state.update_data(task_chat_id=sent.chat.id, task_message_id=sent.message_id)
        return sent
    return None


async def _delete_task_panel(
    bot: Bot,
    state: FSMContext,
    callback_message: Optional[Message] = None,
) -> None:
    """Delete the active task panel message cleanly, ignoring Telegram deletion errors."""
    data = await state.get_data()
    chat_id = data.get("task_chat_id")
    msg_id = data.get("task_message_id")

    if (not chat_id or not msg_id) and callback_message is not None:
        chat_id = callback_message.chat.id
        msg_id = callback_message.message_id

    if chat_id and msg_id:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=msg_id)
        except Exception as exc:
            logger.debug("Could not delete task panel (chat=%s, msg=%s): %s", chat_id, msg_id, exc)


def _format_task_header(data: dict, lang: str) -> str:
    """Compact task credentials reminder kept inside the editable panel during steps."""
    lines = []
    sub_type = (data.get("submission_type") or "").upper()
    if sub_type:
        lines.append(
            tr(
                lang,
                f"📋 <b>Gmail Task — {sub_type} Submission</b>",
                f"📋 <b>জিমেইল কাজ — {sub_type} সাবমিশন</b>",
            )
        )
    if data.get("assigned_email"):
        lines.append(
            tr(
                lang,
                f"📧 <b>Suggested Gmail:</b> <code>{_esc(data['assigned_email'])}</code>",
                f"📧 <b>জিমেইল:</b> <code>{_esc(data['assigned_email'])}</code>",
            )
        )
    if data.get("assigned_password"):
        lines.append(
            tr(
                lang,
                f"🔑 <b>Suggested Password:</b> <code>{_esc(data['assigned_password'])}</code>",
                f"🔑 <b>পাসওয়ার্ড:</b> <code>{_esc(data['assigned_password'])}</code>",
            )
        )
    if data.get("recovery_email"):
        lines.append(
            tr(
                lang,
                f"🔄 <b>Recovery Email:</b> <code>{_esc(data['recovery_email'])}</code>",
                f"🔄 <b>রিকভারি ইমেইল:</b> <code>{_esc(data['recovery_email'])}</code>",
            )
        )
    return "\n".join(lines)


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
        tr(lang, "❌ Task cancelled. Returning to menu.", "❌ কাজ বাতিল করা হয়েছে। মূল মেনুতে ফিরে যাওয়া হচ্ছে।"),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── "Get Task" button ──────────────────────────────────────────────────────

@router.message(StateFilter("*"), F.text.in_(BTN_GET_TASK))
async def btn_get_task(message: Message, state: FSMContext) -> None:
    # Clean up any prior unfinished task panel before starting a fresh one
    if message.bot is not None:
        await _delete_task_panel(message.bot, state)
    await state.clear()

    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)

    wait_msg = await message.answer(
        tr(lang, "⏳ Generating your Gmail task...", "⏳ আপনার জন্য নতুন জিমেইল কাজ তৈরি করা হচ্ছে...")
    )
    await state.update_data(task_chat_id=wait_msg.chat.id, task_message_id=wait_msg.message_id)

    try:
        result = await api.assign_task(tg_id)
    except APIError as exc:
        error_text = exc.detail or tr(lang, "Unable to assign a task right now.", "এই মুহূর্তে কাজ দেওয়া যাচ্ছে না।")
        await _edit_task_panel(message.bot, state, f"⚠️ {_esc(error_text)}", fallback_chat_id=wait_msg.chat.id)  # type: ignore[arg-type]
        await state.clear()
        return
    except Exception:
        await _edit_task_panel(
            message.bot,  # type: ignore[arg-type]
            state,
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।"),
            fallback_chat_id=wait_msg.chat.id,
        )
        await state.clear()
        return

    first_name = result.get("first_name") or ""
    last_name = result.get("last_name") or ""
    email = result.get("email", "")
    password = result.get("password", "")
    recovery = result.get("recovery_email", "")

    lines = [tr(lang, "📋 <b>New Gmail Creation Task</b>\n", "📋 <b>নতুন জিমেইল তৈরির কাজ</b>\n")]
    if first_name or last_name:
        full_name = f"{first_name} {last_name}".strip()
        lines.append(
            tr(
                lang,
                f"👤 <b>Suggested Name:</b> <code>{_esc(full_name)}</code>",
                f"👤 <b>নাম:</b> <code>{_esc(full_name)}</code>",
            )
        )
    lines.extend([
        tr(lang, f"📧 <b>Suggested Gmail:</b> <code>{_esc(email)}</code>", f"📧 <b>জিমেইল:</b> <code>{_esc(email)}</code>"),
        tr(lang, f"🔑 <b>Suggested Password:</b> <code>{_esc(password)}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{_esc(password)}</code>"),
        tr(
            lang,
            f"🔄 <b>Recovery Email (Required):</b> <code>{_esc(recovery)}</code>\n",
            f"🔄 <b>রিকভারি ইমেইল (আবশ্যক):</b> <code>{_esc(recovery)}</code>\n",
        ),
        tr(lang, "📌 <b>Instructions:</b>", "📌 <b>নির্দেশনা:</b>"),
        tr(
            lang,
            "1️⃣ Create a new Gmail account using the recovery email above.",
            "1️⃣ উপরের রিকভারি ইমেইল ব্যবহার করে একটি নতুন জিমেইল অ্যাকাউন্ট তৈরি করুন।",
        ),
        tr(
            lang,
            "2️⃣ Tap any <code>code</code> value above to copy it quickly.",
            "2️⃣ কপি করতে উপরের যেকোনো <code>কোড</code> লেখায় ট্যাপ করুন।",
        ),
        tr(
            lang,
            "3️⃣ Once created, choose <b>Submit Normal</b> or <b>Submit 2FA</b> below:",
            "3️⃣ তৈরি শেষ হলে নিচ থেকে <b>নরমাল সাবমিট</b> বা <b>2FA সাবমিট</b> বেছে নিন:",
        ),
    ])

    await state.update_data(
        task_chat_id=wait_msg.chat.id,
        task_message_id=wait_msg.message_id,
        assigned_email=email,
        assigned_password=password,
        recovery_email=recovery,
    )
    await _edit_task_panel(
        message.bot,  # type: ignore[arg-type]
        state,
        "\n".join(lines),
        reply_markup=submission_type_keyboard(lang),
        fallback_chat_id=wait_msg.chat.id,
    )
    await state.set_state(SubmissionFSM.choosing_type)


# ── Submission type chosen (edits SAME task panel in place) ─────────────────

@router.callback_query(SubmissionFSM.choosing_type, F.data.startswith("submit_type:"))
async def cb_submission_type(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    sub_type = callback.data.split(":")[1]  # type: ignore[union-attr]
    await state.update_data(submission_type=sub_type)

    data = await state.get_data()
    header = _format_task_header(data, lang)
    assigned_email = data.get("assigned_email")
    assigned_password = data.get("assigned_password")

    if assigned_email and assigned_password:
        prompt = tr(
            lang,
            f"{header}\n\n"
            "📧 Send the <b>Gmail address</b> you created\n"
            f"(or tap below to use <code>{_esc(assigned_email)}</code> with the generated password):",
            f"{header}\n\n"
            "📧 আপনি যে <b>জিমেইল ঠিকানা</b> তৈরি করেছেন তা পাঠান\n"
            f"(অথবা নিচের বাটনে ট্যাপ করে <code>{_esc(assigned_email)}</code> ও দেওয়া পাসওয়ার্ড ব্যবহার করুন):",
        )
        kb = use_assigned_credentials_keyboard(lang)
    else:
        prompt = tr(
            lang,
            f"{header}\n\n📧 Please send the <b>email address</b> of the completed account:",
            f"{header}\n\n📧 সম্পন্ন করা অ্যাকাউন্টের <b>ইমেইল ঠিকানা</b> পাঠান:",
        )
        kb = cancel_keyboard(lang)

    await _edit_task_panel(
        callback.bot,  # type: ignore[arg-type]
        state,
        prompt,
        reply_markup=kb,
        callback_message=callback.message,  # type: ignore[arg-type]
    )
    await state.set_state(SubmissionFSM.waiting_email)


# ── Quick-use assigned credentials (edits SAME task panel in place) ─────────

@router.callback_query(SubmissionFSM.waiting_email, F.data == "sub_use_assigned:both")
async def cb_use_assigned_both(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    email = data.get("assigned_email", "")
    password = data.get("assigned_password", "")
    if not email or not password:
        await _edit_task_panel(
            callback.bot,  # type: ignore[arg-type]
            state,
            tr(lang, "⚠️ Generated credentials not found. Please type the email address:", "⚠️ তথ্য পাওয়া যায়নি। অনুগ্রহ করে ইমেইল লিখুন:"),
            reply_markup=cancel_keyboard(lang),
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        return

    await state.update_data(email=email, password=password)
    if data.get("submission_type") == "2fa":
        header = _format_task_header(await state.get_data(), lang)
        await _edit_task_panel(
            callback.bot,  # type: ignore[arg-type]
            state,
            tr(
                lang,
                f"{header}\n\n🔐 Now send the <b>2FA secret key</b>:",
                f"{header}\n\n🔐 এখন <b>2FA সিক্রেট কী</b> পাঠান:",
            ),
            reply_markup=cancel_keyboard(lang),
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(callback.bot, state, lang, callback_message=callback.message)  # type: ignore[arg-type]


@router.callback_query(SubmissionFSM.waiting_password, F.data == "sub_use_assigned:password")
async def cb_use_assigned_password(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    password = data.get("assigned_password", "")
    if not password:
        await _edit_task_panel(
            callback.bot,  # type: ignore[arg-type]
            state,
            tr(lang, "⚠️ Generated password not found. Please type the password:", "⚠️ পাসওয়ার্ড পাওয়া যায়নি। অনুগ্রহ করে পাসওয়ার্ড লিখুন:"),
            reply_markup=cancel_keyboard(lang),
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        return

    await state.update_data(password=password)
    if data.get("submission_type") == "2fa":
        header = _format_task_header(await state.get_data(), lang)
        await _edit_task_panel(
            callback.bot,  # type: ignore[arg-type]
            state,
            tr(
                lang,
                f"{header}\n\n🔐 Now send the <b>2FA secret key</b>:",
                f"{header}\n\n🔐 এখন <b>2FA সিক্রেট কী</b> পাঠান:",
            ),
            reply_markup=cancel_keyboard(lang),
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(callback.bot, state, lang, callback_message=callback.message)  # type: ignore[arg-type]


# ── Email input (edits SAME task panel in place) ────────────────────────────

@router.message(SubmissionFSM.waiting_email)
async def fsm_email(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    email = message.text.strip().lower() if message.text else ""
    data = await state.get_data()
    header = _format_task_header(data, lang)

    if not email or "@" not in email or "." not in email.split("@")[-1]:
        kb = use_assigned_credentials_keyboard(lang) if (data.get("assigned_email") and data.get("assigned_password")) else cancel_keyboard(lang)
        await _edit_task_panel(
            message.bot,  # type: ignore[arg-type]
            state,
            tr(
                lang,
                f"{header}\n\n⚠️ That doesn't look like a valid email address. Please try again:",
                f"{header}\n\n⚠️ এটি সঠিক ইমেইল ঠিকানা নয়। অনুগ্রহ করে আবার লিখুন:",
            ),
            reply_markup=kb,
            fallback_chat_id=message.chat.id,
        )
        return

    await state.update_data(email=email)
    data = await state.get_data()
    if data.get("assigned_password"):
        prompt = tr(
            lang,
            f"{header}\n📧 <b>Selected Email:</b> <code>{_esc(email)}</code>\n\n"
            "🔑 Now send the <b>password</b> (or tap below to use the generated password):",
            f"{header}\n📧 <b>নির্বাচিত ইমেইল:</b> <code>{_esc(email)}</code>\n\n"
            "🔑 এখন <b>পাসওয়ার্ড</b> পাঠান (অথবা নিচের বাটনে ট্যাপ করে দেওয়া পাসওয়ার্ড ব্যবহার করুন):",
        )
        kb = use_assigned_password_keyboard(lang)
    else:
        prompt = tr(
            lang,
            f"{header}\n📧 <b>Selected Email:</b> <code>{_esc(email)}</code>\n\n"
            "🔑 Now send the <b>password</b>:",
            f"{header}\n📧 <b>নির্বাচিত ইমেইল:</b> <code>{_esc(email)}</code>\n\n"
            "🔑 এখন <b>পাসওয়ার্ড</b> পাঠান:",
        )
        kb = cancel_keyboard(lang)

    await _edit_task_panel(
        message.bot,  # type: ignore[arg-type]
        state,
        prompt,
        reply_markup=kb,
        fallback_chat_id=message.chat.id,
    )
    await state.set_state(SubmissionFSM.waiting_password)


# ── Password input (edits SAME task panel in place) ─────────────────────────

@router.message(SubmissionFSM.waiting_password)
async def fsm_password(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    password = message.text.strip() if message.text else ""
    data = await state.get_data()
    header = _format_task_header(data, lang)

    if not password:
        kb = use_assigned_password_keyboard(lang) if data.get("assigned_password") else cancel_keyboard(lang)
        await _edit_task_panel(
            message.bot,  # type: ignore[arg-type]
            state,
            tr(
                lang,
                f"{header}\n\n⚠️ Password cannot be empty. Please try again:",
                f"{header}\n\n⚠️ পাসওয়ার্ড খালি রাখা যাবে না। অনুগ্রহ করে আবার লিখুন:",
            ),
            reply_markup=kb,
            fallback_chat_id=message.chat.id,
        )
        return

    await state.update_data(password=password)
    if data.get("submission_type") == "2fa":
        await _edit_task_panel(
            message.bot,  # type: ignore[arg-type]
            state,
            tr(
                lang,
                f"{header}\n\n🔐 Now send the <b>2FA secret key</b>:",
                f"{header}\n\n🔐 এখন <b>2FA সিক্রেট কী</b> পাঠান:",
            ),
            reply_markup=cancel_keyboard(lang),
            fallback_chat_id=message.chat.id,
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(message.bot, state, lang, fallback_chat_id=message.chat.id)  # type: ignore[arg-type]


# ── 2FA key input (edits SAME task panel in place) ──────────────────────────

@router.message(SubmissionFSM.waiting_2fa_key)
async def fsm_2fa_key(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    key = message.text.strip() if message.text else ""
    data = await state.get_data()
    header = _format_task_header(data, lang)

    if not key:
        await _edit_task_panel(
            message.bot,  # type: ignore[arg-type]
            state,
            tr(
                lang,
                f"{header}\n\n⚠️ 2FA secret key cannot be empty. Please try again:",
                f"{header}\n\n⚠️ 2FA সিক্রেট কী খালি রাখা যাবে না। অনুগ্রহ করে আবার লিখুন:",
            ),
            reply_markup=cancel_keyboard(lang),
            fallback_chat_id=message.chat.id,
        )
        return

    await state.update_data(secret_key_2fa=key)
    await _show_confirmation(message.bot, state, lang, fallback_chat_id=message.chat.id)  # type: ignore[arg-type]


# ── Confirmation (edits SAME task panel in place) ───────────────────────────

async def _show_confirmation(
    bot: Bot,
    state: FSMContext,
    lang: str,
    fallback_chat_id: Optional[int] = None,
    callback_message: Optional[Message] = None,
) -> None:
    data = await state.get_data()
    sub_type = str(data.get("submission_type", "normal")).upper()
    lines = [
        tr(
            lang,
            f"📝 <b>Submission Confirmation ({sub_type})</b>\n",
            f"📝 <b>সাবমিশন নিশ্চিতকরণ ({sub_type})</b>\n",
        ),
        tr(lang, f"📧 <b>Email:</b> <code>{_esc(data.get('email'))}</code>", f"📧 <b>ইমেইল:</b> <code>{_esc(data.get('email'))}</code>"),
        tr(lang, f"🔑 <b>Password:</b> <code>{_esc(data.get('password'))}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{_esc(data.get('password'))}</code>"),
    ]
    if data.get("recovery_email"):
        lines.append(
            tr(
                lang,
                f"🔄 <b>Recovery Email:</b> <code>{_esc(data['recovery_email'])}</code>",
                f"🔄 <b>রিকভারি ইমেইল:</b> <code>{_esc(data['recovery_email'])}</code>",
            )
        )
    if data.get("secret_key_2fa"):
        lines.append(
            tr(
                lang,
                f"🔐 <b>2FA Key:</b> <code>{_esc(data['secret_key_2fa'])}</code>",
                f"🔐 <b>2FA কী:</b> <code>{_esc(data['secret_key_2fa'])}</code>",
            )
        )
    lines.append(tr(lang, "\nPlease confirm or edit:", "\nঅনুগ্রহ করে নিশ্চিত করুন বা পরিবর্তন করুন:"))

    await _edit_task_panel(
        bot,
        state,
        "\n".join(lines),
        reply_markup=confirm_keyboard("sub_confirm", lang),
        fallback_chat_id=fallback_chat_id,
        callback_message=callback_message,
    )
    await state.set_state(SubmissionFSM.confirming)


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:yes")
async def cb_confirm_submit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await get_user_lang(tg_id)
    data = await state.get_data()
    submitted_email = str(data.get("email") or "").strip()
    sub_type_label = str(data.get("submission_type") or "normal").upper()

    # Disable buttons in place while submitting
    await _edit_task_panel(
        callback.bot,  # type: ignore[arg-type]
        state,
        tr(lang, "⏳ Submitting your Gmail account...", "⏳ আপনার জিমেইল অ্যাকাউন্ট সাবমিট করা হচ্ছে..."),
        reply_markup=None,
        callback_message=callback.message,  # type: ignore[arg-type]
    )

    try:
        await api.submit_account(
            telegram_id=tg_id,
            submission_type=data["submission_type"],
            email=submitted_email,
            password=data["password"],
            recovery_email=data.get("recovery_email"),
            secret_key_2fa=data.get("secret_key_2fa"),
        )
    except APIError as exc:
        await _edit_task_panel(
            callback.bot,  # type: ignore[arg-type]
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
    except Exception:
        await _edit_task_panel(
            callback.bot,  # type: ignore[arg-type]
            state,
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।"),
            reply_markup=None,
            callback_message=callback.message,  # type: ignore[arg-type]
        )
        await state.clear()
        return

    # 1. Auto-delete the editable task panel message completely
    chat_id = data.get("task_chat_id") or (callback.message.chat.id if callback.message else tg_id)
    await _delete_task_panel(callback.bot, state, callback_message=callback.message)  # type: ignore[arg-type]
    await state.clear()

    # 2. Send ONE separate standalone confirmation message naming the specific Gmail address
    confirm_msg = tr(
        lang,
        "✅ <b>Submission Received!</b>\n\n"
        f"📧 <b>Gmail:</b> <code>{_esc(submitted_email)}</code> ({sub_type_label})\n"
        "📌 <b>Status:</b> Pending admin review\n\n"
        "Your work for this Gmail account has been taken and recorded.\n"
        "You'll be notified and credited once an admin reviews it. 🎉\n\n"
        "💡 Tap <b>📋 Get Task</b> anytime to create another Gmail right away!",
        "✅ <b>সাবমিশন গ্রহণ করা হয়েছে!</b>\n\n"
        f"📧 <b>জিমেইল:</b> <code>{_esc(submitted_email)}</code> ({sub_type_label})\n"
        "📌 <b>অবস্থা:</b> অ্যাডমিন রিভিউয়ের জন্য পেন্ডিং\n\n"
        "এই জিমেইল অ্যাকাউন্টের জন্য আপনার কাজ সফলভাবে গ্রহণ করা হয়েছে।\n"
        "অ্যাডমিন রিভিউ সম্পন্ন হলে আপনাকে জানানো হবে এবং ব্যালেন্স যোগ হবে। 🎉\n\n"
        "💡 অপেক্ষা না করে এখনই <b>📋 কাজ নিন</b> ট্যাপ করে নতুন আরেকটি জিমেইল তৈরি করুন!",
    )
    await callback.bot.send_message(  # type: ignore[union-attr]
        chat_id=chat_id,
        text=confirm_msg,
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:edit")
async def cb_edit_submit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    header = _format_task_header(data, lang)
    kb = use_assigned_credentials_keyboard(lang) if (data.get("assigned_email") and data.get("assigned_password")) else cancel_keyboard(lang)

    await _edit_task_panel(
        callback.bot,  # type: ignore[arg-type]
        state,
        tr(
            lang,
            f"{header}\n\n📧 Please re-enter the <b>email address</b>:",
            f"{header}\n\n📧 অনুগ্রহ করে <b>ইমেইল ঠিকানা</b> আবার লিখুন:",
        ),
        reply_markup=kb,
        callback_message=callback.message,  # type: ignore[arg-type]
    )
    await state.set_state(SubmissionFSM.waiting_email)


# ── Cancel handler (all states) ─────────────────────────────────────────────

@router.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await _cancel(callback, state)
