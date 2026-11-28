"""Inline and reply keyboards used throughout the bot."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton


# ── Main menu (reply keyboard – always visible) ─────────────────────────────

def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📋 Get Task"), KeyboardButton(text="💰 Balance")],
            [KeyboardButton(text="📤 Withdraw"), KeyboardButton(text="👤 Profile")],
            [KeyboardButton(text="📢 Channel"), KeyboardButton(text="ℹ️ Help")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


# ── Submission type selection ────────────────────────────────────────────────

def submission_type_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📝 Submit Normal", callback_data="submit_type:normal"),
                InlineKeyboardButton(text="🔐 Submit 2FA", callback_data="submit_type:2fa"),
            ],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="cancel")],
        ]
    )


def use_assigned_credentials_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Use Generated Email & Password", callback_data="sub_use_assigned:both")],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="cancel")],
        ]
    )


def use_assigned_password_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔑 Use Generated Password", callback_data="sub_use_assigned:password")],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="cancel")],
        ]
    )


# ── Withdrawal method selection ─────────────────────────────────────────────

def withdrawal_method_keyboard() -> InlineKeyboardMarkup:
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
            [InlineKeyboardButton(text="❌ Cancel", callback_data="cancel")],
        ]
    )


# ── Confirm / Edit ──────────────────────────────────────────────────────────

def confirm_keyboard(prefix: str = "confirm") -> InlineKeyboardMarkup:
    """Generic confirm/edit keyboard. *prefix* differentiates callback contexts."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Confirm", callback_data=f"{prefix}:yes"),
                InlineKeyboardButton(text="✏️ Edit", callback_data=f"{prefix}:edit"),
            ],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="cancel")],
        ]
    )


# ── Cancel (standalone) ─────────────────────────────────────────────────────

def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Cancel", callback_data="cancel")],
        ]
    )


# ── Back to menu ────────────────────────────────────────────────────────────

def back_to_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Back to Menu", callback_data="back_to_menu")],
        ]
    )
