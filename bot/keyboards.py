"""Localized inline and reply keyboards used throughout the bot (English & Bangla)."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton

from bot.i18n import MENU_LABELS, tr


# ── Main menu (reply keyboard – Settings placed at the very bottom) ──────────

def main_menu_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    labels = MENU_LABELS["bn"] if lang == "bn" else MENU_LABELS["en"]
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=labels["get_task"]), KeyboardButton(text=labels["balance"])],
            [KeyboardButton(text=labels["withdraw"]), KeyboardButton(text=labels["profile"])],
            [KeyboardButton(text=labels["channel"]),  KeyboardButton(text=labels["help"])],
            [KeyboardButton(text=labels["settings"])],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


# ── Language selection keyboard ──────────────────────────────────────────────

def language_selection_keyboard(show_back: bool = False, lang: str = "en") -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🇬🇧 English", callback_data="set_lang:en"),
            InlineKeyboardButton(text="🇧🇩 বাংলা", callback_data="set_lang:bn"),
        ]
    ]
    if show_back:
        rows.append([
            InlineKeyboardButton(
                text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"),
                callback_data="back_to_menu",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ── Submission type & clean task confirmation keyboards ──────────────────────

def submission_type_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=tr(lang, "📝 Submit Normal", "📝 নরমাল সাবমিট"),
                    callback_data="submit_type:normal",
                ),
                InlineKeyboardButton(
                    text=tr(lang, "🔐 Submit 2FA", "🔐 2FA সাবমিট"),
                    callback_data="submit_type:2fa",
                ),
            ],
        ]
    )


def task_ready_confirm_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    """Clean single inline confirmation button on the generated Gmail task card."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=tr(
                        lang,
                        "✅ Confirm If Everything Is Ready",
                        "✅ সবকিছু ঠিক থাকলে কনফার্ম করুন",
                    ),
                    callback_data="sub_ready:confirm",
                )
            ],
        ]
    )


def task_final_confirm_keyboard(lang: str = "en", allow_edit_2fa: bool = False) -> InlineKeyboardMarkup:
    """Final certainty-check confirmation keyboard (no Cancel clutter)."""
    rows = [
        [
            InlineKeyboardButton(
                text=tr(lang, "✅ Confirm & Submit", "✅ নিশ্চিত ও সাবমিট করুন"),
                callback_data="sub_confirm:yes",
            )
        ]
    ]
    if allow_edit_2fa:
        rows.append([
            InlineKeyboardButton(
                text=tr(lang, "✏️ Change 2FA Key", "✏️ 2FA কী পরিবর্তন করুন"),
                callback_data="sub_confirm:edit_2fa",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def use_assigned_credentials_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return task_ready_confirm_keyboard(lang)


def use_assigned_password_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return task_ready_confirm_keyboard(lang)


# ── Withdrawal method selection ─────────────────────────────────────────────

def withdrawal_method_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💳 Binance Pay", callback_data="wd_method:binance_pay"),
                InlineKeyboardButton(text="🪙 BSC USDT", callback_data="wd_method:bsc_usdt"),
            ],
            [
                InlineKeyboardButton(text="📱 bKash", callback_data="wd_method:bkash"),
                InlineKeyboardButton(text="📱 Nagad", callback_data="wd_method:nagad"),
            ],
            [InlineKeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"), callback_data="cancel")],
        ]
    )


# ── Confirm / Edit ──────────────────────────────────────────────────────────

def confirm_keyboard(prefix: str = "confirm", lang: str = "en") -> InlineKeyboardMarkup:
    """Generic confirm/edit keyboard. *prefix* differentiates callback contexts."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=tr(lang, "✅ Confirm", "✅ নিশ্চিত করুন"), callback_data=f"{prefix}:yes"),
                InlineKeyboardButton(text=tr(lang, "✏️ Edit", "✏️ পরিবর্তন করুন"), callback_data=f"{prefix}:edit"),
            ],
            [InlineKeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"), callback_data="cancel")],
        ]
    )


# ── Cancel (standalone) ─────────────────────────────────────────────────────

def cancel_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"), callback_data="cancel")],
        ]
    )


# ── Back to menu ────────────────────────────────────────────────────────────

def back_to_menu_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"), callback_data="back_to_menu")],
        ]
    )
