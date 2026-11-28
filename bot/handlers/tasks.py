"""Task assignment (persistent recovery Gmail + generated credentials) and submission flow with FSM."""

from __future__ import annotations

import logging

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery

from bot.api_client import api, APIError
from bot.keyboards import (
    submission_type_keyboard,
    use_assigned_credentials_keyboard,
    use_assigned_password_keyboard,
    confirm_keyboard,
    cancel_keyboard,
    main_menu_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="tasks")


# ── FSM states ──────────────────────────────────────────────────────────────

class SubmissionFSM(StatesGroup):
    choosing_type = State()
    waiting_email = State()
    waiting_password = State()
    waiting_2fa_key = State()
    confirming = State()


# ── Helper: cancel and clear state ──────────────────────────────────────────

async def _cancel(event: Message | CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    target = event if isinstance(event, Message) else event.message
    await target.answer(  # type: ignore[union-attr]
        "❌ Operation cancelled. Returning to menu.",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


# ── "Get Task" button ──────────────────────────────────────────────────────

@router.message(F.text == "📋 Get Task")
async def btn_get_task(message: Message, state: FSMContext) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]

    wait_msg = await message.answer("⏳ Generating your Gmail task...")

    try:
        result = await api.assign_task(tg_id)
    except APIError as exc:
        error_text = exc.detail or "Unable to assign a task right now."
        await wait_msg.edit_text(f"⚠️ {error_text}", parse_mode="HTML")
        return
    except Exception:
        await wait_msg.edit_text("❌ Connection error. Please try again later.")
        return

    first_name = result.get("first_name") or ""
    last_name = result.get("last_name") or ""
    email = result.get("email", "")
    password = result.get("password", "")
    recovery = result.get("recovery_email", "")

    lines = ["📋 <b>New Gmail Creation Task</b>\n"]
    if first_name or last_name:
        full_name = f"{first_name} {last_name}".strip()
        lines.append(f"👤 <b>Suggested Name:</b> <code>{full_name}</code>")
    lines.extend([
        f"📧 <b>Suggested Gmail:</b> <code>{email}</code>",
        f"🔑 <b>Suggested Password:</b> <code>{password}</code>",
        f"🔄 <b>Recovery Email (Required):</b> <code>{recovery}</code>\n",
        "📌 <b>Instructions:</b>",
        "1️⃣ Create a new Gmail account using the recovery email above.",
        "2️⃣ Tap any <code>code</code> value above to copy it quickly.",
        "3️⃣ Once created, choose <b>Submit Normal</b> or <b>Submit 2FA</b> below:",
    ])

    await wait_msg.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=submission_type_keyboard(),
    )

    # Save assigned info in FSM
    await state.update_data(
        assigned_email=email,
        assigned_password=password,
        recovery_email=recovery,
    )
    await state.set_state(SubmissionFSM.choosing_type)


# ── Submission type chosen ──────────────────────────────────────────────────

@router.callback_query(SubmissionFSM.choosing_type, F.data.startswith("submit_type:"))
async def cb_submission_type(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    sub_type = callback.data.split(":")[1]  # "normal" or "2fa"  # type: ignore[union-attr]
    await state.update_data(submission_type=sub_type)

    data = await state.get_data()
    assigned_email = data.get("assigned_email")
    assigned_password = data.get("assigned_password")

    if assigned_email and assigned_password:
        await callback.message.answer(  # type: ignore[union-attr]
            "📧 Send the <b>Gmail address</b> you created\n"
            f"(or tap below to use <code>{assigned_email}</code> with the generated password):",
            parse_mode="HTML",
            reply_markup=use_assigned_credentials_keyboard(),
        )
    else:
        await callback.message.answer(  # type: ignore[union-attr]
            "📧 Please send the <b>email address</b> of the completed account:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    await state.set_state(SubmissionFSM.waiting_email)


# ── Quick-use assigned credentials ──────────────────────────────────────────

@router.callback_query(SubmissionFSM.waiting_email, F.data == "sub_use_assigned:both")
async def cb_use_assigned_both(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    email = data.get("assigned_email", "")
    password = data.get("assigned_password", "")
    if not email or not password:
        await callback.message.answer(  # type: ignore[union-attr]
            "⚠️ Generated credentials not found. Please type the email address:",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(email=email, password=password)
    if data.get("submission_type") == "2fa":
        await callback.message.answer(  # type: ignore[union-attr]
            "🔐 Now send the <b>2FA secret key</b>:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(callback.message, state)  # type: ignore[arg-type]


@router.callback_query(SubmissionFSM.waiting_password, F.data == "sub_use_assigned:password")
async def cb_use_assigned_password(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    password = data.get("assigned_password", "")
    if not password:
        await callback.message.answer(  # type: ignore[union-attr]
            "⚠️ Generated password not found. Please type the password:",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(password=password)
    if data.get("submission_type") == "2fa":
        await callback.message.answer(  # type: ignore[union-attr]
            "🔐 Now send the <b>2FA secret key</b>:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(callback.message, state)  # type: ignore[arg-type]


# ── Email input ─────────────────────────────────────────────────────────────

@router.message(SubmissionFSM.waiting_email)
async def fsm_email(message: Message, state: FSMContext) -> None:
    email = message.text.strip().lower() if message.text else ""
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        await message.answer("⚠️ That doesn't look like a valid email address. Try again:")
        return
    await state.update_data(email=email)

    data = await state.get_data()
    if data.get("assigned_password"):
        await message.answer(
            "🔑 Now send the <b>password</b> (or tap below to use the generated password):",
            parse_mode="HTML",
            reply_markup=use_assigned_password_keyboard(),
        )
    else:
        await message.answer(
            "🔑 Now send the <b>password</b>:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    await state.set_state(SubmissionFSM.waiting_password)


# ── Password input ──────────────────────────────────────────────────────────

@router.message(SubmissionFSM.waiting_password)
async def fsm_password(message: Message, state: FSMContext) -> None:
    password = message.text.strip() if message.text else ""
    if not password:
        await message.answer("⚠️ Password cannot be empty. Try again:")
        return
    await state.update_data(password=password)

    data = await state.get_data()
    if data.get("submission_type") == "2fa":
        await message.answer(
            "🔐 Now send the <b>2FA secret key</b>:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(message, state)


# ── 2FA key input ───────────────────────────────────────────────────────────

@router.message(SubmissionFSM.waiting_2fa_key)
async def fsm_2fa_key(message: Message, state: FSMContext) -> None:
    key = message.text.strip() if message.text else ""
    if not key:
        await message.answer("⚠️ 2FA key cannot be empty. Try again:")
        return
    await state.update_data(secret_key_2fa=key)
    await _show_confirmation(message, state)


# ── Confirmation ────────────────────────────────────────────────────────────

async def _show_confirmation(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    sub_type = data.get("submission_type", "normal").upper()
    lines = [
        f"📝 <b>Submission Confirmation ({sub_type})</b>\n",
        f"📧 <b>Email:</b> <code>{data.get('email')}</code>",
        f"🔑 <b>Password:</b> <code>{data.get('password')}</code>",
    ]
    if data.get("recovery_email"):
        lines.append(f"🔄 <b>Recovery Email:</b> <code>{data['recovery_email']}</code>")
    if data.get("secret_key_2fa"):
        lines.append(f"🔐 <b>2FA Key:</b> <code>{data['secret_key_2fa']}</code>")
    lines.append("\nPlease confirm or edit:")

    await message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=confirm_keyboard("sub_confirm"),
    )
    await state.set_state(SubmissionFSM.confirming)


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:yes")
async def cb_confirm_submit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    tg_id = callback.from_user.id

    await callback.message.edit_text("⏳ Submitting...")  # type: ignore[union-attr]

    try:
        await api.submit_account(
            telegram_id=tg_id,
            submission_type=data["submission_type"],
            email=data["email"],
            password=data["password"],
            recovery_email=data.get("recovery_email"),
            secret_key_2fa=data.get("secret_key_2fa"),
        )
    except APIError as exc:
        await callback.message.edit_text(  # type: ignore[union-attr]
            f"❌ Submission failed: {exc.detail or 'Unknown error'}",
            parse_mode="HTML",
        )
        await state.clear()
        return
    except Exception:
        await callback.message.edit_text(  # type: ignore[union-attr]
            "❌ Connection error. Please try again later.",
        )
        await state.clear()
        return

    await callback.message.edit_text(  # type: ignore[union-attr]
        "✅ <b>Account submitted successfully!</b>\n\n"
        "Your submission is now pending admin review.\n"
        "You'll be credited once it's approved. 🎉",
        parse_mode="HTML",
    )
    await callback.message.answer(  # type: ignore[union-attr]
        "🏠 Returning to menu.",
        reply_markup=main_menu_keyboard(),
    )
    await state.clear()


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:edit")
async def cb_edit_submit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    # Restart from email input, keep submission_type & recovery_email
    await callback.message.answer(  # type: ignore[union-attr]
        "📧 Please re-enter the <b>email address</b>:",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )
    await state.set_state(SubmissionFSM.waiting_email)


# ── Cancel handler (all states) ─────────────────────────────────────────────

@router.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await _cancel(callback, state)
