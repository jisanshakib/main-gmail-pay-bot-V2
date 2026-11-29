"""Localized Withdrawal flow with FSM, dynamic min_withdrawal, and USD + BDT display (English & Bangla)."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery

from bot.api_client import api, APIError
from bot.i18n import (
    BTN_WITHDRAW,
    format_bdt,
    format_rate,
    format_usd_bdt,
    get_user_lang,
    parse_bdt_rate,
    tr,
)
from bot.keyboards import (
    back_to_menu_keyboard,
    cancel_keyboard,
    confirm_keyboard,
    main_menu_keyboard,
    withdrawal_method_keyboard,
)

logger = logging.getLogger(__name__)
router = Router(name="withdrawals")

_METHOD_LABELS = {
    "binance_pay": "💳 Binance Pay",
    "bsc_usdt": "🪙 BSC USDT",
    "bkash": "📱 bKash",
    "nagad": "📱 Nagad",
}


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

@router.message(F.text.in_(BTN_WITHDRAW))
async def btn_withdraw(message: Message, state: FSMContext) -> None:
    tg_id = message.from_user.id  # type: ignore[union-attr]

    # Parallelize independent reads (short-TTL lang/settings + always-live balance)
    lang_res, bal_res, settings_res = await asyncio.gather(
        get_user_lang(tg_id),
        api.get_balance(tg_id),
        api.get_settings(),
        return_exceptions=True,
    )
    lang = lang_res if isinstance(lang_res, str) else "en"

    if isinstance(bal_res, BaseException) or not isinstance(bal_res, dict):
        await message.answer(
            tr(lang, "❌ Connection error. Please try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।")
        )
        return

    bal = bal_res
    bot_settings = settings_res if isinstance(settings_res, dict) else {}

    main_balance = _parse_float(bal.get("main_balance"), 0.0)
    min_withdrawal = _parse_float(bot_settings.get("min_withdrawal"), 0.0)
    rate = parse_bdt_rate(bot_settings)

    bal_str = format_usd_bdt(main_balance, rate)
    min_str = format_usd_bdt(min_withdrawal, rate)
    rate_str = format_rate(rate)

    if main_balance <= 0:
        await message.answer(
            tr(
                lang,
                f"💰 Your available balance is <b>{bal_str}</b>.\n"
                f"📌 Minimum withdrawal: <b>{min_str}</b>\n"
                f"💱 Current rate: <b>$1 = {rate_str}</b>\n\n"
                "Complete tasks to earn rewards first!",
                f"💰 আপনার মূল ব্যালেন্স <b>{bal_str}</b>।\n"
                f"📌 সর্বনিম্ন উত্তোলন: <b>{min_str}</b>\n"
                f"💱 বর্তমান রেট: <b>$1 = {rate_str}</b>\n\n"
                "আগে কাজ সম্পন্ন করে আয় করুন!",
            ),
            parse_mode="HTML",
            reply_markup=back_to_menu_keyboard(lang),
        )
        return

    if min_withdrawal > 0 and main_balance < min_withdrawal:
        await message.answer(
            tr(
                lang,
                "⚠️ <b>Balance below minimum withdrawal limit</b>\n\n"
                f"💵 Available: <b>{bal_str}</b>\n"
                f"📌 Minimum withdrawal: <b>{min_str}</b>\n"
                f"💱 Rate: <b>$1 = {rate_str}</b>\n\n"
                "Complete more tasks to reach the minimum withdrawal amount.",
                "⚠️ <b>আপনার ব্যালেন্স সর্বনিম্ন উত্তোলন সীমার নিচে</b>\n\n"
                f"💵 মূল ব্যালেন্স: <b>{bal_str}</b>\n"
                f"📌 সর্বনিম্ন উত্তোলন: <b>{min_str}</b>\n"
                f"💱 বর্তমান রেট: <b>$1 = {rate_str}</b>\n\n"
                "সর্বনিম্ন সীমায় পৌঁছাতে আরও কাজ সম্পন্ন করুন।",
            ),
            parse_mode="HTML",
            reply_markup=back_to_menu_keyboard(lang),
        )
        return

    await state.update_data(
        available_balance=main_balance,
        min_withdrawal=min_withdrawal,
        usd_to_bdt_rate=rate,
    )
    await message.answer(
        tr(
            lang,
            "📤 <b>Withdrawal</b>\n\n"
            f"💵 Available: <b>{bal_str}</b>\n"
            f"📌 Minimum withdrawal: <b>{min_str}</b>\n"
            f"💱 Exchange Rate: <b>{rate_str} / $1</b>\n\n"
            "Choose a withdrawal method:",
            "📤 <b>টাকা উত্তোলন</b>\n\n"
            f"💵 মূল ব্যালেন্স: <b>{bal_str}</b>\n"
            f"📌 সর্বনিম্ন উত্তোলন: <b>{min_str}</b>\n"
            f"💱 বিনিময় হার: <b>{rate_str} / $1</b>\n\n"
            "উত্তোলনের মাধ্যম বেছে নিন:",
        ),
        parse_mode="HTML",
        reply_markup=withdrawal_method_keyboard(lang),
    )
    await state.set_state(WithdrawalFSM.choosing_method)


# ── Method selection ────────────────────────────────────────────────────────

@router.callback_query(WithdrawalFSM.choosing_method, F.data.startswith("wd_method:"))
async def cb_wd_method(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    method = callback.data.split(":")[1]  # type: ignore[union-attr]
    await state.update_data(method=method)

    if method in ("bkash", "nagad"):
        prompt = tr(
            lang,
            "📱 Send your <b>phone number</b>:",
            "📱 আপনার <b>মোবাইল নম্বর</b> লিখুন:",
        )
    else:
        prompt = tr(
            lang,
            "🔗 Send your <b>wallet address / Pay ID</b>:",
            "🔗 আপনার <b>ওয়ালেট ঠিকানা / Pay ID</b> লিখুন:",
        )
    await callback.message.answer(  # type: ignore[union-attr]
        prompt, parse_mode="HTML", reply_markup=cancel_keyboard(lang)
    )
    await state.set_state(WithdrawalFSM.waiting_address)


# ── Address / phone ─────────────────────────────────────────────────────────

@router.message(WithdrawalFSM.waiting_address)
async def fsm_address(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    addr = message.text.strip() if message.text else ""
    if not addr:
        await message.answer(
            tr(lang, "⚠️ Please enter a valid address or number:", "⚠️ অনুগ্রহ করে সঠিক ঠিকানা বা নম্বর দিন:")
        )
        return
    await state.update_data(wallet_or_number=addr)

    data = await state.get_data()
    min_wd = _parse_float(data.get("min_withdrawal"), 0.0)
    avail = _parse_float(data.get("available_balance"), 0.0)
    rate = _parse_float(data.get("usd_to_bdt_rate"), 125.0)
    rate_str = format_rate(rate)

    await message.answer(
        tr(
            lang,
            f"💲 Enter the amount in <b>USD ($)</b> to withdraw\n"
            f"(min <b>{format_usd_bdt(min_wd, rate)}</b>, max <b>{format_usd_bdt(avail, rate)}</b>)\n"
            f"💱 Rate: <b>{rate_str}/$</b>:",
            f"💲 উত্তোলনের পরিমাণ <b>USD ($)-এ</b> লিখুন\n"
            f"(সর্বনিম্ন <b>{format_usd_bdt(min_wd, rate)}</b>, সর্বোচ্চ <b>{format_usd_bdt(avail, rate)}</b>)\n"
            f"💱 বর্তমান রেট: <b>{rate_str}/$</b>:",
        ),
        parse_mode="HTML",
        reply_markup=cancel_keyboard(lang),
    )
    await state.set_state(WithdrawalFSM.waiting_amount)


# ── Amount ──────────────────────────────────────────────────────────────────

@router.message(WithdrawalFSM.waiting_amount)
async def fsm_amount(message: Message, state: FSMContext) -> None:
    lang = await get_user_lang(message.from_user.id)  # type: ignore[union-attr]
    raw = (message.text or "").strip().replace("$", "").replace(",", "")
    try:
        amount = float(raw)
        assert amount > 0
    except (ValueError, AssertionError):
        await message.answer(
            tr(lang, "⚠️ Enter a valid positive USD amount (e.g., 5.00):", "⚠️ সঠিক ধনাত্মক USD পরিমাণ লিখুন (যেমন: 5.00):")
        )
        return

    data = await state.get_data()
    min_wd = _parse_float(data.get("min_withdrawal"), 0.0)
    avail = _parse_float(data.get("available_balance"), 0.0)
    rate = _parse_float(data.get("usd_to_bdt_rate"), 125.0)

    if amount < min_wd:
        await message.answer(
            tr(
                lang,
                f"⚠️ Minimum withdrawal is <b>{format_usd_bdt(min_wd, rate)}</b>. Try again:",
                f"⚠️ সর্বনিম্ন উত্তোলন <b>{format_usd_bdt(min_wd, rate)}</b>। আবার চেষ্টা করুন:",
            ),
            parse_mode="HTML",
        )
        return

    if amount > avail:
        await message.answer(
            tr(
                lang,
                f"⚠️ Amount exceeds your balance (<b>{format_usd_bdt(avail, rate)}</b>). Try again:",
                f"⚠️ পরিমাণটি আপনার ব্যালেন্সের চেয়ে বেশি (<b>{format_usd_bdt(avail, rate)}</b>)। আবার চেষ্টা করুন:",
            ),
            parse_mode="HTML",
        )
        return

    await state.update_data(amount=amount)
    await _show_wd_confirmation(message, state, lang)


# ── Confirmation ────────────────────────────────────────────────────────────

async def _show_wd_confirmation(message: Message, state: FSMContext, lang: str) -> None:
    data, settings_res = await asyncio.gather(
        state.get_data(),
        api.get_settings(),
        return_exceptions=True,
    )
    if not isinstance(data, dict):
        data = await state.get_data()
    method_label = _METHOD_LABELS.get(data["method"], data["method"])
    amount = _parse_float(data.get("amount"), 0.0)

    if isinstance(settings_res, dict):
        rate = parse_bdt_rate(settings_res, default=_parse_float(data.get("usd_to_bdt_rate"), 125.0))
        await state.update_data(usd_to_bdt_rate=rate)
    else:
        rate = _parse_float(data.get("usd_to_bdt_rate"), 125.0)

    rate_str = format_rate(rate)
    bdt_str = format_bdt(amount, rate)

    text = tr(
        lang,
        "📤 <b>Withdrawal Summary</b>\n\n"
        f"📌 <b>Method:</b> {method_label}\n"
        f"📍 <b>Address:</b> <code>{data['wallet_or_number']}</code>\n"
        f"💵 <b>Amount (USD):</b> <b>${amount:,.2f}</b>\n"
        f"💱 <b>Rate:</b> <b>{rate_str}/$</b>\n"
        f"🇧🇩 <b>Equivalent (BDT):</b> <b>{bdt_str}</b>\n\n"
        f"<i>You are withdrawing ${amount:,.2f} — Rate: {rate_str}/$ — Equivalent: {bdt_str}</i>\n\n"
        "Please confirm:",
        "📤 <b>উত্তোলনের সারসংক্ষেপ</b>\n\n"
        f"📌 <b>মাধ্যম:</b> {method_label}\n"
        f"📍 <b>ঠিকানা/নম্বর:</b> <code>{data['wallet_or_number']}</code>\n"
        f"💵 <b>পরিমাণ (USD):</b> <b>${amount:,.2f}</b>\n"
        f"💱 <b>রেট:</b> <b>{rate_str}/$</b>\n"
        f"🇧🇩 <b>সমপরিমাণ (BDT):</b> <b>{bdt_str}</b>\n\n"
        f"<i>আপনি ${amount:,.2f} উত্তোলন করছেন — রেট: {rate_str}/$ — সমপরিমাণ: {bdt_str}</i>\n\n"
        "অনুগ্রহ করে নিশ্চিত করুন:",
    )
    await message.answer(
        text, parse_mode="HTML", reply_markup=confirm_keyboard("wd_confirm", lang)
    )
    await state.set_state(WithdrawalFSM.confirming)


@router.callback_query(WithdrawalFSM.confirming, F.data == "wd_confirm:yes")
async def cb_confirm_wd(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    tg_id = callback.from_user.id
    lang = await get_user_lang(tg_id)
    data = await state.get_data()

    await callback.message.edit_text(  # type: ignore[union-attr]
        tr(lang, "⏳ Processing withdrawal...", "⏳ উত্তোলনের অনুরোধ প্রক্রিয়া করা হচ্ছে...")
    )

    try:
        await api.request_withdrawal(
            telegram_id=tg_id,
            method=data["method"],
            wallet_or_number=data["wallet_or_number"],
            amount=data["amount"],
        )
    except APIError as exc:
        await callback.message.edit_text(  # type: ignore[union-attr]
            tr(
                lang,
                f"❌ Withdrawal failed: {exc.detail or 'Unknown error'}",
                f"❌ উত্তোলন ব্যর্থ হয়েছে: {exc.detail or 'অজানা ত্রুটি'}",
            ),
            parse_mode="HTML",
        )
        await state.clear()
        return
    except Exception:
        await callback.message.edit_text(  # type: ignore[union-attr]
            tr(lang, "❌ Connection error. Try again later.", "❌ সংযোগে সমস্যা হয়েছে। পরে আবার চেষ্টা করুন।"),
        )
        await state.clear()
        return

    amount = _parse_float(data.get("amount"), 0.0)
    rate = _parse_float(data.get("usd_to_bdt_rate"), 125.0)
    bdt_str = format_bdt(amount, rate)
    rate_str = format_rate(rate)

    await callback.message.edit_text(  # type: ignore[union-attr]
        tr(
            lang,
            "✅ <b>Withdrawal request submitted!</b>\n\n"
            f"💵 Amount: <b>${amount:,.2f}</b> ({bdt_str} @ {rate_str}/$)\n"
            "Your request is being processed. ⏳",
            "✅ <b>উত্তোলনের অনুরোধ জমা হয়েছে!</b>\n\n"
            f"💵 পরিমাণ: <b>${amount:,.2f}</b> ({bdt_str} @ {rate_str}/$)\n"
            "আপনার অনুরোধটি প্রক্রিয়াধীন আছে। ⏳",
        ),
        parse_mode="HTML",
    )
    await callback.message.answer(  # type: ignore[union-attr]
        tr(lang, "🏠 Returning to menu.", "🏠 মূল মেনুতে ফিরে যাওয়া হচ্ছে।"),
        reply_markup=main_menu_keyboard(lang),
    )
    await state.clear()


@router.callback_query(WithdrawalFSM.confirming, F.data == "wd_confirm:edit")
async def cb_edit_wd(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    lang = await get_user_lang(callback.from_user.id)
    data = await state.get_data()
    min_wd = _parse_float(data.get("min_withdrawal"), 0.0)
    avail = _parse_float(data.get("available_balance"), 0.0)
    rate = _parse_float(data.get("usd_to_bdt_rate"), 125.0)

    await callback.message.answer(  # type: ignore[union-attr]
        tr(
            lang,
            "📤 <b>Withdrawal</b>\n\n"
            f"💵 Available: <b>{format_usd_bdt(avail, rate)}</b>\n"
            f"📌 Minimum withdrawal: <b>{format_usd_bdt(min_wd, rate)}</b>\n"
            f"💱 Rate: <b>{format_rate(rate)}/$</b>\n\n"
            "Choose a withdrawal method:",
            "📤 <b>টাকা উত্তোলন</b>\n\n"
            f"💵 মূল ব্যালেন্স: <b>{format_usd_bdt(avail, rate)}</b>\n"
            f"📌 সর্বনিম্ন উত্তোলন: <b>{format_usd_bdt(min_wd, rate)}</b>\n"
            f"💱 রেট: <b>{format_rate(rate)}/$</b>\n\n"
            "উত্তোলনের মাধ্যম বেছে নিন:",
        ),
        parse_mode="HTML",
        reply_markup=withdrawal_method_keyboard(lang),
    )
    await state.set_state(WithdrawalFSM.choosing_method)
