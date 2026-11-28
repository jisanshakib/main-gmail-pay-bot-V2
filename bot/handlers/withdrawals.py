"""Withdrawal flow with FSM and dynamic minimum withdrawal limit."""

from __future__ import annotations

import logging

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery

from bot.api_client import api, APIError
from bot.keyboards import (
    withdrawal_method_keyboard,
    confirm_keyboard,
    cancel_keyboard,
    main_menu_keyboard,
    back_to_menu_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="withdrawals")

_METHOD_LABELS = {
    "binance_pay": "💳 Binance Pay",
    "bsc_usdt": "🪙 BSC USDT",
    "bkash": "📱 bKash",
    "nagad": "📱 Nagad",
}


# ── FSM states ──────────────────────────────────────────────────────────────

class WithdrawalFSM(StatesGroup):
    choosing_method = State()
    waiting_address = State()
    waiting_amount = State()
    confirming = State()


def _parse_float(val, default: float = 0.0) -> float:
    try:
        return float(val) if val not in (None, "") else default
    except (ValueError, TypeError):
        return default


# ── Entry point ─────────────────────────────────────────────────────────────

@router.message(F.text == "📤 Withdraw")
async def btn_withdraw(message: Message, state: FSMContext) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]

    try:
        bal = await api.get_balance(tg_id)
    except Exception:
        await message.answer("❌ Connection error. Please try again later.")
        return

    try:
        bot_settings = await api.get_settings()
    except Exception:
        bot_settings = {}

    main_balance = _parse_float(bal.get("main_balance"), 0.0)
    min_withdrawal = _parse_float(bot_settings.get("min_withdrawal"), 0.0)

    if main_balance <= 0:
        await message.answer(
            "💰 Your available balance is <b>$0.00</b>.\n"
            f"📌 Minimum withdrawal: <b>${min_withdrawal:,.2f}</b>\n\n"
            "Complete tasks to earn rewards first!",
            parse_mode="HTML",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    if min_withdrawal > 0 and main_balance < min_withdrawal:
        await message.answer(
            "⚠️ <b>Balance below minimum withdrawal limit</b>\n\n"
            f"💵 Available: <b>${main_balance:,.2f}</b>\n"
            f"📌 Minimum withdrawal: <b>${min_withdrawal:,.2f}</b>\n\n"
            "Complete more tasks to reach the minimum withdrawal amount.",
            parse_mode="HTML",
            reply_markup=back_to_menu_keyboard(),
        )
        return

    await state.update_data(available_balance=main_balance, min_withdrawal=min_withdrawal)
    await message.answer(
        "📤 <b>Withdrawal</b>\n\n"
        f"💵 Available: <b>${main_balance:,.2f}</b>\n"
        f"📌 Minimum withdrawal: <b>${min_withdrawal:,.2f}</b>\n\n"
        "Choose a withdrawal method:",
        parse_mode="HTML",
        reply_markup=withdrawal_method_keyboard(),
    )
    await state.set_state(WithdrawalFSM.choosing_method)


# ── Method selection ────────────────────────────────────────────────────────

@router.callback_query(WithdrawalFSM.choosing_method, F.data.startswith("wd_method:"))
async def cb_wd_method(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    method = callback.data.split(":")[1]  # type: ignore[union-attr]
    await state.update_data(method=method)

    prompt = (
        "📱 Send your <b>phone number</b>:"
        if method in ("bkash", "nagad")
        else "🔗 Send your <b>wallet address</b>:"
    )
    await callback.message.answer(  # type: ignore[union-attr]
        prompt, parse_mode="HTML", reply_markup=cancel_keyboard()
    )
    await state.set_state(WithdrawalFSM.waiting_address)


# ── Address / phone ─────────────────────────────────────────────────────────

@router.message(WithdrawalFSM.waiting_address)
async def fsm_address(message: Message, state: FSMContext) -> None:
    addr = message.text.strip() if message.text else ""
    if not addr:
        await message.answer("⚠️ Please enter a valid address or number:")
        return
    await state.update_data(wallet_or_number=addr)

    data = await state.get_data()
    min_wd = _parse_float(data.get("min_withdrawal"), 0.0)
    avail = _parse_float(data.get("available_balance"), 0.0)
    await message.answer(
        f"💲 Enter the amount to withdraw "
        f"(min <b>${min_wd:,.2f}</b>, max <b>${avail:,.2f}</b>):",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )
    await state.set_state(WithdrawalFSM.waiting_amount)


# ── Amount ──────────────────────────────────────────────────────────────────

@router.message(WithdrawalFSM.waiting_amount)
async def fsm_amount(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip().replace("$", "").replace(",", "")
    try:
        amount = float(raw)
        assert amount > 0
    except (ValueError, AssertionError):
        await message.answer("⚠️ Enter a valid positive number:")
        return

    data = await state.get_data()
    min_wd = _parse_float(data.get("min_withdrawal"), 0.0)
    avail = _parse_float(data.get("available_balance"), 0.0)

    if amount < min_wd:
        await message.answer(
            f"⚠️ Minimum withdrawal is <b>${min_wd:,.2f}</b>. Try again:",
            parse_mode="HTML",
        )
        return

    if amount > avail:
        await message.answer(
            f"⚠️ Amount exceeds your balance (<b>${avail:,.2f}</b>). Try again:",
            parse_mode="HTML",
        )
        return

    await state.update_data(amount=amount)
    await _show_wd_confirmation(message, state)


# ── Confirmation ────────────────────────────────────────────────────────────

async def _show_wd_confirmation(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    method_label = _METHOD_LABELS.get(data["method"], data["method"])
    text = (
        "📤 <b>Withdrawal Summary</b>\n\n"
        f"📌 Method: {method_label}\n"
        f"📍 Address: <code>{data['wallet_or_number']}</code>\n"
        f"💲 Amount: <b>${data['amount']:,.2f}</b>\n\n"
        "Please confirm:"
    )
    await message.answer(
        text, parse_mode="HTML", reply_markup=confirm_keyboard("wd_confirm")
    )
    await state.set_state(WithdrawalFSM.confirming)


@router.callback_query(WithdrawalFSM.confirming, F.data == "wd_confirm:yes")
async def cb_confirm_wd(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    tg_id = callback.from_user.id

    await callback.message.edit_text("⏳ Processing withdrawal...")  # type: ignore[union-attr]

    try:
        await api.request_withdrawal(
            telegram_id=tg_id,
            method=data["method"],
            wallet_or_number=data["wallet_or_number"],
            amount=data["amount"],
        )
    except APIError as exc:
        await callback.message.edit_text(  # type: ignore[union-attr]
            f"❌ Withdrawal failed: {exc.detail or 'Unknown error'}",
            parse_mode="HTML",
        )
        await state.clear()
        return
    except Exception:
        await callback.message.edit_text(  # type: ignore[union-attr]
            "❌ Connection error. Try again later.",
        )
        await state.clear()
        return

    await callback.message.edit_text(  # type: ignore[union-attr]
        "✅ <b>Withdrawal request submitted!</b>\n\n"
        f"💲 Amount: <b>${data['amount']:,.2f}</b>\n"
        "Your request is being processed. ⏳",
        parse_mode="HTML",
    )
    await callback.message.answer(  # type: ignore[union-attr]
        "🏠 Returning to menu.",
        reply_markup=main_menu_keyboard(),
    )
    await state.clear()


@router.callback_query(WithdrawalFSM.confirming, F.data == "wd_confirm:edit")
async def cb_edit_wd(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    data = await state.get_data()
    min_wd = _parse_float(data.get("min_withdrawal"), 0.0)
    avail = _parse_float(data.get("available_balance"), 0.0)
    await callback.message.answer(  # type: ignore[union-attr]
        "📤 <b>Withdrawal</b>\n\n"
        f"💵 Available: <b>${avail:,.2f}</b>\n"
        f"📌 Minimum withdrawal: <b>${min_wd:,.2f}</b>\n\n"
        "Choose a withdrawal method:",
        parse_mode="HTML",
        reply_markup=withdrawal_method_keyboard(),
    )
    await state.set_state(WithdrawalFSM.choosing_method)
