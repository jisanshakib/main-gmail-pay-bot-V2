"""Localized inline and reply keyboards used throughout the bot (English & Bangla)."""

from __future__ import annotations

from functools import lru_cache

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton

from bot.i18n import MENU_LABELS, tr


# ── Main menu (reply keyboard – Settings placed at the very bottom) ──────────

@lru_cache(maxsize=4)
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


# ── Bottom Reply Keyboards for Settings, Balance, Profile, Channel, Help & Withdraw ─

@lru_cache(maxsize=4)
def back_to_menu_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Clean bottom Reply Keyboard with Back to Main Menu button."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=8)
def language_reply_keyboard(show_back: bool = False, lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard for language selection (English / বাংলা) and optional Back to Menu."""
    rows = [
        [KeyboardButton(text="🇬🇧 English"), KeyboardButton(text="🇧🇩 বাংলা")],
    ]
    if show_back:
        rows.append([KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"))])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def balance_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard shown on Balance view (Withdraw, Profile, Back to Menu)."""
    labels = MENU_LABELS["bn"] if lang == "bn" else MENU_LABELS["en"]
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=labels["withdraw"]), KeyboardButton(text=labels["profile"])],
            [KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def profile_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard shown on Profile view (Get Task, Balance, Back to Menu)."""
    labels = MENU_LABELS["bn"] if lang == "bn" else MENU_LABELS["en"]
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=labels["get_task"]), KeyboardButton(text=labels["balance"])],
            [KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def profile_inline_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    """Inline button below Profile message to open Last 7 Days History."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=tr(lang, "📜 History (Last 7 Days)", "📜 হিস্ট্রি (Last 7 Days)"),
                    callback_data="profile:history_7d",
                )
            ]
        ]
    )


@lru_cache(maxsize=4)
def profile_history_inline_keyboard(lang: str = "en") -> InlineKeyboardMarkup:
    """Inline button below Last 7 Days History message to return cleanly to Profile."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=tr(lang, "🔙 Back to Profile", "🔙 প্রোফাইল"),
                    callback_data="profile:back",
                )
            ]
        ]
    )


@lru_cache(maxsize=4)
def help_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard shown on About Bot view (Get Task, Settings, Back to Menu)."""
    labels = MENU_LABELS["bn"] if lang == "bn" else MENU_LABELS["en"]
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=labels["get_task"]), KeyboardButton(text=labels["settings"])],
            [KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def withdrawal_method_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard for selecting withdrawal method + Cancel / Back to Menu."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💳 Binance Pay"), KeyboardButton(text="🪙 BSC USDT")],
            [KeyboardButton(text="📱 bKash"), KeyboardButton(text="📱 Nagad")],
            [
                KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল")),
                KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন")),
            ],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def withdrawal_cancel_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard during withdrawal address / amount entry."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল")),
                KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন")),
            ],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def withdrawal_confirm_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard for withdrawal summary confirmation."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=tr(lang, "✅ Confirm", "✅ নিশ্চিত করুন")),
                KeyboardButton(text=tr(lang, "✏️ Edit", "✏️ পরিবর্তন করুন")),
            ],
            [
                KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল")),
                KeyboardButton(text=tr(lang, "🏠 Back to Menu", "🏠 মেনুতে ফিরুন")),
            ],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


# ── Legacy inline language selection keyboard (backwards compatibility) ──────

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


# ── Dynamic Bottom Reply Keyboards for Active Task Steps ─────────────────────

@lru_cache(maxsize=32)
def task_type_reply_keyboard(
    lang: str,
    normal_reward_display: str,
    two_fa_reward_display: str,
) -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard for Step 1: Normal & 2FA task buttons showing live USD + BDT earnings + Cancel."""
    normal_btn = tr(
        lang,
        f"📄 Normal Task — {normal_reward_display}",
        f"📄 Normal কাজ — {normal_reward_display}",
    )
    two_fa_btn = tr(
        lang,
        f"🔐 2FA Task — {two_fa_reward_display}",
        f"🔐 2FA কাজ — {two_fa_reward_display}",
    )
    cancel_btn = tr(lang, "❌ Cancel", "❌ বাতিল")
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=normal_btn)],
            [KeyboardButton(text=two_fa_btn)],
            [KeyboardButton(text=cancel_btn)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def task_ready_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard for Normal task review step + Cancel."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(
                    text=tr(
                        lang,
                        "✅ Confirm If Everything Is Ready",
                        "✅ সবকিছু ঠিক থাকলে কনফার্ম করুন",
                    )
                )
            ],
            [KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def task_2fa_key_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard while awaiting the 2FA secret key + Cancel."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=8)
def task_final_confirm_reply_keyboard(lang: str = "en", allow_edit_2fa: bool = False) -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard for final confirmation step + Cancel (before submitting to admin)."""
    rows = [
        [KeyboardButton(text=tr(lang, "✅ Confirm & Submit", "✅ নিশ্চিত ও সাবমিট করুন"))],
    ]
    if allow_edit_2fa:
        rows.append([
            KeyboardButton(text=tr(lang, "✏️ Change 2FA Key", "✏️ 2FA কী পরিবর্তন করুন"))
        ])
    rows.append([KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"))])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
    )


@lru_cache(maxsize=4)
def task_recovery_retry_reply_keyboard(lang: str = "en") -> ReplyKeyboardMarkup:
    """Bottom Reply Keyboard after 1st recovery verification warning: Retry or Cancel."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=tr(lang, "🔄 Retry Verification", "🔄 আবার যাচাই করুন"))],
            [KeyboardButton(text=tr(lang, "❌ Cancel", "❌ বাতিল"))],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


# ── Legacy inline task keyboards (preserved for backwards-compatible imports) ─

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
    """Legacy inline keyboard (kept for backwards-compatible imports)."""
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
    """Legacy inline keyboard (kept for backwards-compatible imports)."""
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
