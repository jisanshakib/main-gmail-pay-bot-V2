"""Localized Task assignment (persistent recovery Gmail + generated credentials) and submission flow with FSM."""

from __future__ import annotations

import logging

from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery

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


async def _cancel(event: Message | CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    tg_id = event.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)
    target = event if isinstance(event, Message) else event.message
    await target.answer(  # type: ignore[union-attr]
        tr(lang, "❌ Operation cancelled. Returning to menu.", "❌ বাতিল করা হয়েছে। মূল মেনুতে ফিরে যাওয়া হচ্ছে।"),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(lang),
    )


# ── "Get Task" button ──────────────────────────────────────────────────────

@router.message(StateFilter("*"), F.text.in_(BTN_GET_TASK))
async def btn_get_task(message: Message, state: FSMContext) -> None:
    await state.clear()
    tg_id = message.from_user.id  # type: ignore[union-attr]
    lang = await get_user_lang(tg_id)

    wait_msg = await message.answer(
        tr(lang, "⏳ Generating your Gmail task...", "⏳ আপনার জন্য নতুন জিমেইল কাজ তৈরি করা হচ্ছে...")
    )

    try:
        result = await api.assign_task(tg_id)
    except APIError as exc:
        error_text = exc.detail or tr(lang, "Unable to assign a task right now.", "এই মুহূর্তে কাজ দেওয়া যাচ্ছে না।")
        await wait_msg.edit_text(f"⚠️ {error_text}", parse_mode="HTML")
        return
    except Exception:
        await wait_msg.edit_text(
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।")
        )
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
            tr(lang, f"👤 <b>Suggested Name:</b> <code>{full_name}</code>", f"👤 <b>নাম:</b> <code>{full_name}</code>")
        )
    lines.extend([
        tr(lang, f"📧 <b>Suggested Gmail:</b> <code>{email}</code>", f"📧 <b>জিমেইল:</b> <code>{email}</code>"),
        tr(lang, f"🔑 <b>Suggested Password:</b> <code>{password}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{password}</code>"),
        tr(
            lang,
            f"🔄 <b>Recovery Email (Required):</b> <code>{recovery}</code>\n",
            f"🔄 <b>রিকভারি ইমেইল (আবশ্যক):</b> <code>{recovery}</code>\n",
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

    await wait_msg.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=submission_type_keyboard(lang),
    )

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
    lang = await get_user_lang(callback.from_user.id)
    sub_type = callback.data.split(":")[1]  # type: ignore[union-attr]
    await state.update_data(submission_type=sub_type)

    data = await state.get_data()
    assigned_email = data.get("assigned_email")
    assigned_password = data.get("assigned_password")

    if assigned_email and assigned_password:
        await callback.message.answer(  # type: ignore[union-attr]
            tr(
                lang,
                "📧 Send the <b>Gmail address</b> you created\n"
                f"(or tap below to use <code>{assigned_email}</code> with the generated password):",
                "📧 আপনি যে <b>জিমেইল ঠিকানা</b> তৈরি করেছেন তা পাঠান\n"
                f"(অথবা নিচের বাটনে ট্যাপ করে <code>{assigned_email}</code> ও দেওয়া পাসওয়ার্ড ব্যবহার করুন):",
            ),
            parse_mode="HTML",
            reply_markup=use_assigned_credentials_keyboard(lang),
        )
    else:
        await callback.message.answer(  # type: ignore[union-attr]
            tr(
                lang,
                "📧 Please send the <b>email address</b> of the completed account:",
                "📧 সম্পন্ন করা অ্যাকাউন্টের <b>ইমেইল ঠিকানা</b> পাঠান:",
            ),
            parse_mode="HTML",
            reply_markup=cancel_keyboard(lang),
        )
    await state.set_state(SubmissionFSM.waiting_email)


# ── Quick-use assigned credentials ──────────────────────────────────────────

@router.callback_query(SubmissionFSM.waiting_email, F.data == "sub_use_assigned:both")
async def cb_use_assigned_both(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    email = data.get("assigned_email", "")
    password = data.get("assigned_password", "")
    if not email or not password:
        await callback.message.answer(  # type: ignore[union-attr]
            tr(lang, "⚠️ Generated credentials not found. Please type the email address:", "⚠️ তথ্য পাওয়া যায়নি। অনুগ্রহ করে ইমেইল লিখুন:"),
            reply_markup=cancel_keyboard(lang),
        )
        return

    await state.update_data(email=email, password=password)
    if data.get("submission_type") == "2fa":
        await callback.message.answer(  # type: ignore[union-attr]
            tr(lang, "🔐 Now send the <b>2FA secret key</b>:", "🔐 এখন <b>2FA সিক্রেট কী</b> পাঠান:"),
            parse_mode="HTML",
            reply_markup=cancel_keyboard(lang),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(callback.message, state, lang)  # type: ignore[arg-type]


@router.callback_query(SubmissionFSM.waiting_password, F.data == "sub_use_assigned:password")
async def cb_use_assigned_password(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    password = data.get("assigned_password", "")
    if not password:
        await callback.message.answer(  # type: ignore[union-attr]
            tr(lang, "⚠️ Generated password not found. Please type the password:", "⚠️ পাসওয়ার্ড পাওয়া যায়নি। অনুগ্রহ করে পাসওয়ার্ড লিখুন:"),
            reply_markup=cancel_keyboard(lang),
        )
        return

    await state.update_data(password=password)
    if data.get("submission_type") == "2fa":
        await callback.message.answer(  # type: ignore[union-attr]
            tr(lang, "🔐 Now send the <b>2FA secret key</b>:", "🔐 এখন <b>2FA সিক্রেট কী</b> পাঠান:"),
            parse_mode="HTML",
            reply_markup=cancel_keyboard(lang),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(callback.message, state, lang)  # type: ignore[arg-type]


# ── Email input ─────────────────────────────────────────────────────────────

@router.message(SubmissionFSM.waiting_email)
async def fsm_email(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    email = message.text.strip().lower() if message.text else ""
    if not email or "@" not in email or "." not in email.split("@")[-1]:
        await message.answer(
            tr(lang, "⚠️ That doesn't look like a valid email address. Try again:", "⚠️ এটি সঠিক ইমেইল ঠিকানা নয়। আবার লিখুন:")
        )
        return
    await state.update_data(email=email)

    data = await state.get_data()
    if data.get("assigned_password"):
        await message.answer(
            tr(
                lang,
                "🔑 Now send the <b>password</b> (or tap below to use the generated password):",
                "🔑 এখন <b>পাসওয়ার্ড</b> পাঠান (অথবা নিচের বাটনে ট্যাপ করে দেওয়া পাসওয়ার্ড ব্যবহার করুন):",
            ),
            parse_mode="HTML",
            reply_markup=use_assigned_password_keyboard(lang),
        )
    else:
        await message.answer(
            tr(lang, "🔑 Now send the <b>password</b>:", "🔑 এখন <b>পাসওয়ার্ড</b> পাঠান:"),
            parse_mode="HTML",
            reply_markup=cancel_keyboard(lang),
        )
    await state.set_state(SubmissionFSM.waiting_password)


# ── Password input ──────────────────────────────────────────────────────────

@router.message(SubmissionFSM.waiting_password)
async def fsm_password(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    password = message.text.strip() if message.text else ""
    if not password:
        await message.answer(
            tr(lang, "⚠️ Password cannot be empty. Try again:", "⚠️ পাসওয়ার্ড খালি রাখা যাবে না। আবার লিখুন:")
        )
        return
    await state.update_data(password=password)

    data = await state.get_data()
    if data.get("submission_type") == "2fa":
        await message.answer(
            tr(lang, "🔐 Now send the <b>2FA secret key</b>:", "🔐 এখন <b>2FA সিক্রেট কী</b> পাঠান:"),
            parse_mode="HTML",
            reply_markup=cancel_keyboard(lang),
        )
        await state.set_state(SubmissionFSM.waiting_2fa_key)
    else:
        await _show_confirmation(message, state, lang)


# ── 2FA key input ───────────────────────────────────────────────────────────

@router.message(SubmissionFSM.waiting_2fa_key)
async def fsm_2fa_key(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    key = message.text.strip() if message.text else ""
    if not key:
        await message.answer(
            tr(lang, "⚠️ 2FA key cannot be empty. Try again:", "⚠️ 2FA কী খালি রাখা যাবে না। আবার লিখুন:")
        )
        return
    await state.update_data(secret_key_2fa=key)
    await _show_confirmation(message, state, lang)


# ── Confirmation ────────────────────────────────────────────────────────────

async def _show_confirmation(message: Message, state: FSMContext, lang: str) -> None:
    data = await state.get_data()
    sub_type = data.get("submission_type", "normal").upper()
    lines = [
        tr(
            lang,
            f"📝 <b>Submission Confirmation ({sub_type})</b>\n",
            f"📝 <b>সাবমিশন নিশ্চিতকরণ ({sub_type})</b>\n",
        ),
        tr(lang, f"📧 <b>Email:</b> <code>{data.get('email')}</code>", f"📧 <b>ইমেইল:</b> <code>{data.get('email')}</code>"),
        tr(lang, f"🔑 <b>Password:</b> <code>{data.get('password')}</code>", f"🔑 <b>পাসওয়ার্ড:</b> <code>{data.get('password')}</code>"),
    ]
    if data.get("recovery_email"):
        lines.append(
            tr(
                lang,
                f"🔄 <b>Recovery Email:</b> <code>{data['recovery_email']}</code>",
                f"🔄 <b>রিকভারি ইমেইল:</b> <code>{data['recovery_email']}</code>",
            )
        )
    if data.get("secret_key_2fa"):
        lines.append(
            tr(
                lang,
                f"🔐 <b>2FA Key:</b> <code>{data['secret_key_2fa']}</code>",
                f"🔐 <b>2FA কী:</b> <code>{data['secret_key_2fa']}</code>",
            )
        )
    lines.append(tr(lang, "\nPlease confirm or edit:", "\nঅনুগ্রহ করে নিশ্চিত করুন বা পরিবর্তন করুন:"))

    await message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=confirm_keyboard("sub_confirm", lang),
    )
    await state.set_state(SubmissionFSM.confirming)


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:yes")
async def cb_confirm_submit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await get_user_lang(tg_id)
    data = await state.get_data()

    await callback.message.edit_text(  # type: ignore[union-attr]
        tr(lang, "⏳ Submitting...", "⏳ সাবমিট করা হচ্ছে...")
    )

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
            tr(
                lang,
                f"❌ Submission failed: {exc.detail or 'Unknown error'}",
                f"❌ সাবমিশন ব্যর্থ হয়েছে: {exc.detail or 'অজানা ত্রুটি'}",
            ),
            parse_mode="HTML",
        )
        await state.clear()
        return
    except Exception:
        await callback.message.edit_text(  # type: ignore[union-attr]
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।"),
        )
        await state.clear()
        return

    await callback.message.edit_text(  # type: ignore[union-attr]
        tr(
            lang,
            "✅ <b>Account submitted successfully!</b>\n\n"
            "Your submission is now pending admin review.\n"
            "You'll be credited once it's approved. 🎉\n\n"
            "💡 You can tap <b>📋 Get Task</b> right away to create another Gmail without waiting!",
            "✅ <b>অ্যাকাউন্ট সফলভাবে সাবমিট হয়েছে!</b>\n\n"
            "আপনার সাবমিশন এখন অ্যাডমিন রিভিউয়ের জন্য অপেক্ষমাণ।\n"
            "অনুমোদিত হলে আপনার ব্যালেন্সে টাকা যোগ হয়ে যাবে। 🎉\n\n"
            "💡 অপেক্ষা না করে এখনই <b>📋 কাজ নিন</b> ট্যাপ করে নতুন আরেকটি জিমেইল তৈরি করতে পারবেন!",
        ),
        parse_mode="HTML",
    )
    await callback.message.answer(  # type: ignore[union-attr]
        tr(lang, "🏠 Returning to menu.", "🏠 মূল মেনুতে ফিরে যাওয়া হচ্ছে।"),
        reply_markup=main_menu_keyboard(lang),
    )
    await state.clear()


@router.callback_query(SubmissionFSM.confirming, F.data == "sub_confirm:edit")
async def cb_edit_submit(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    await callback.message.answer(  # type: ignore[union-attr]
        tr(lang, "📧 Please re-enter the <b>email address</b>:", "📧 অনুগ্রহ করে <b>ইমেইল ঠিকানা</b> আবার লিখুন:"),
        parse_mode="HTML",
        reply_markup=cancel_keyboard(lang),
    )
    await state.set_state(SubmissionFSM.waiting_email)


# ── Cancel handler (all states) ─────────────────────────────────────────────

@router.callback_query(F.data == "cancel")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await _cancel(callback, state)
