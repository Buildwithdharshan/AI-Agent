"""Inline keyboards for the NexoraAI Telegram bot."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

CB_START_CHAT = "tg:start_chat"
CB_RESET = "tg:reset"
CB_HELP = "tg:help"


def build_welcome_keyboard(frontend_url: str | None = None) -> InlineKeyboardMarkup:
    """Primary inline keyboard shown on /start and /cancel."""
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="Start Chat", callback_data=CB_START_CHAT)],
        [
            InlineKeyboardButton(text="Reset Conversation", callback_data=CB_RESET),
            InlineKeyboardButton(text="Help", callback_data=CB_HELP),
        ],
    ]
    if frontend_url:
        rows.append([InlineKeyboardButton(text="Visit NexoraAI", url=frontend_url)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_chat_actions_keyboard() -> InlineKeyboardMarkup:
    """Compact helper keyboard shown after /reset or /chat."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Reset Conversation", callback_data=CB_RESET),
                InlineKeyboardButton(text="Help", callback_data=CB_HELP),
            ]
        ]
    )
