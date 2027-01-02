"""aiogram 3.x message, command, and inline-keyboard handlers for NexoraAI."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from telegram_bot.api_client import (
    AccountNotLinkedError,
    BackendUnavailableError,
    NexoraApiClient,
    NexoraApiError,
    RateLimitedError,
)
from telegram_bot.dedup import MessageGuard
from telegram_bot.formatter import format_sources_footer, split_telegram_message
from telegram_bot.keyboards import (
    CB_HELP,
    CB_RESET,
    CB_START_CHAT,
    build_chat_actions_keyboard,
    build_welcome_keyboard,
)

logger = logging.getLogger(__name__)

WELCOME_TEXT = (
    "Welcome to NexoraAI!\n\n"
    "Your intelligent AI assistant is ready.\n\n"
    "Ask questions, explore your uploaded knowledge, and get AI-powered answers directly through Telegram."
)

HELP_TEXT = (
    "NexoraAI Bot Commands\n\n"
    "/start — Welcome message & quick actions\n"
    "/chat — Start chatting with NexoraAI\n"
    "/reset — Reset your current conversation\n"
    "/cancel — Cancel the current operation\n"
    "/link <code> — Link your NexoraAI account (code from Settings → Telegram Bot)\n"
    "/unlink — Unlink your NexoraAI account\n"
    "/help — Show this help message\n\n"
    "Tip: Simply send any text message to ask NexoraAI a question. "
    "Answers automatically search your permitted documents when relevant."
)


async def _safe_send_chunks(message: Message, text: str) -> None:
    """Send text split cleanly under Telegram limits, falling back safely if formatting fails."""
    chunks = split_telegram_message(text)
    if not chunks:
        return
    for chunk in chunks:
        try:
            await message.answer(chunk, parse_mode="Markdown")
        except TelegramAPIError:
            try:
                await message.answer(chunk)
            except TelegramAPIError:
                logger.warning("Failed to deliver Telegram message chunk to chat_id=%s", message.chat.id)
                return


async def process_user_prompt(
    message: Message,
    *,
    api_client: NexoraApiClient,
    guard: MessageGuard,
    max_message_length: int,
) -> None:
    """Validate, deduplicate, serialize per user, forward to NexoraAI, and reply."""
    if message.from_user is None:
        return
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = (message.text or "").strip()

    if not text:
        await message.answer("Please send a non-empty text message so I can help.")
        return

    if len(text) > max_message_length:
        await message.answer(
            f"Your message is too long ({len(text)} characters). "
            f"Please keep it under {max_message_length} characters."
        )
        return

    if guard.is_duplicate(chat_id, message.message_id):
        return

    retry_in = guard.check_cooldown(user_id)
    if retry_in > 0:
        await message.answer(f"Please wait {retry_in:.1f}s before sending another message.")
        return

    lock = guard.get_user_lock(user_id)
    async with lock:
        try:
            if message.bot is not None:
                await message.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
        except Exception:
            pass

        try:
            result = await api_client.send_message(
                telegram_user_id=user_id,
                telegram_chat_id=chat_id,
                telegram_username=message.from_user.username,
                telegram_message_id=message.message_id,
                message=text,
                use_rag=True,
            )
        except AccountNotLinkedError as exc:
            await message.answer(exc.user_message)
            return
        except RateLimitedError as exc:
            await message.answer(exc.user_message)
            return
        except BackendUnavailableError as exc:
            await message.answer(exc.user_message)
            return
        except NexoraApiError as exc:
            await message.answer(exc.user_message or "Sorry, something went wrong. Please try again.")
            return
        except Exception:
            logger.exception("Unexpected error handling Telegram message for user_id=%s", user_id)
            await message.answer("Sorry, I ran into an unexpected problem. Please try again shortly.")
            return

        if result.get("duplicate"):
            return

        answer = str(result.get("response") or "").strip()
        if not answer:
            answer = "I received an empty response from NexoraAI. Please try rephrasing your question."

        sources_footer = format_sources_footer(result.get("sources"))
        full_reply = f"{answer}{sources_footer}" if sources_footer else answer
        if result.get("reset_occurred"):
            full_reply = f"_(Started a fresh conversation because the previous one was unavailable.)_\n\n{full_reply}"

        await _safe_send_chunks(message, full_reply)


def create_telegram_router(
    *,
    api_client: NexoraApiClient,
    guard: MessageGuard,
    frontend_url: str | None = None,
    max_message_length: int = 4000,
) -> Router:
    """Create a configured aiogram 3 Router wired to the NexoraAI API client."""
    router = Router(name="nexora_telegram")
    active_chat_users: set[int] = set()

    @router.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        if message.from_user:
            active_chat_users.add(message.from_user.id)
        await message.answer(WELCOME_TEXT, reply_markup=build_welcome_keyboard(frontend_url))

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        await message.answer(HELP_TEXT, reply_markup=build_welcome_keyboard(frontend_url))

    @router.message(Command("chat"))
    async def cmd_chat(message: Message) -> None:
        if message.from_user:
            active_chat_users.add(message.from_user.id)
        await message.answer(
            "NexoraAI chat mode is ready. Send your question anytime!",
            reply_markup=build_chat_actions_keyboard(),
        )

    @router.message(Command("cancel"))
    async def cmd_cancel(message: Message) -> None:
        if message.from_user:
            active_chat_users.discard(message.from_user.id)
        await message.answer(
            "Operation cancelled. Use the buttons below whenever you're ready to continue.",
            reply_markup=build_welcome_keyboard(frontend_url),
        )

    @router.message(Command("reset"))
    async def cmd_reset(message: Message) -> None:
        if message.from_user is None:
            return
        try:
            await api_client.reset_conversation(
                telegram_user_id=message.from_user.id,
                telegram_chat_id=message.chat.id,
            )
            guard.reset_user(message.from_user.id)
            await message.answer(
                "Your conversation has been reset. Send a message to start fresh!",
                reply_markup=build_chat_actions_keyboard(),
            )
        except NexoraApiError as exc:
            await message.answer(exc.user_message)
        except Exception:
            logger.exception("Error resetting Telegram conversation")
            await message.answer("Could not reset your conversation right now. Please try again.")

    @router.message(Command("link"))
    async def cmd_link(message: Message) -> None:
        if message.from_user is None:
            return
        parts = (message.text or "").strip().split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await message.answer(
                "Usage: /link YOUR_CODE\n\n"
                "Generate a one-time link code inside NexoraAI → Settings → Telegram Bot."
            )
            return
        code = parts[1].strip()
        try:
            info = await api_client.link_account(
                telegram_user_id=message.from_user.id,
                telegram_chat_id=message.chat.id,
                telegram_username=message.from_user.username,
                code=code,
            )
            org_label = info.get("organization_name") or "your workspace"
            await message.answer(
                f"Account linked to {org_label}! You can now chat with NexoraAI right here.",
                reply_markup=build_chat_actions_keyboard(),
            )
        except NexoraApiError as exc:
            await message.answer(exc.user_message)
        except Exception:
            logger.exception("Error linking Telegram account")
            await message.answer("Could not link your account right now. Please try again.")

    @router.message(Command("unlink"))
    async def cmd_unlink(message: Message) -> None:
        if message.from_user is None:
            return
        try:
            await api_client.unlink_account(message.from_user.id)
            active_chat_users.discard(message.from_user.id)
            await message.answer(
                "Your Telegram account has been unlinked from NexoraAI.",
                reply_markup=build_welcome_keyboard(frontend_url),
            )
        except NexoraApiError as exc:
            await message.answer(exc.user_message)
        except Exception:
            logger.exception("Error unlinking Telegram account")
            await message.answer("Could not unlink your account right now. Please try again.")

    @router.callback_query(F.data == CB_START_CHAT)
    async def cb_start_chat(query: CallbackQuery) -> None:
        await query.answer()
        if query.from_user:
            active_chat_users.add(query.from_user.id)
        if query.message:
            await query.message.answer(
                "Ready! Type any question and NexoraAI will respond.",
                reply_markup=build_chat_actions_keyboard(),
            )

    @router.callback_query(F.data == CB_HELP)
    async def cb_help(query: CallbackQuery) -> None:
        await query.answer()
        if query.message:
            await query.message.answer(HELP_TEXT, reply_markup=build_welcome_keyboard(frontend_url))

    @router.callback_query(F.data == CB_RESET)
    async def cb_reset(query: CallbackQuery) -> None:
        await query.answer()
        if not query.message or not query.from_user:
            return
        try:
            await api_client.reset_conversation(
                telegram_user_id=query.from_user.id,
                telegram_chat_id=query.message.chat.id,
            )
            guard.reset_user(query.from_user.id)
            await query.message.answer(
                "Your conversation has been reset. Send a message to start fresh!",
                reply_markup=build_chat_actions_keyboard(),
            )
        except NexoraApiError as exc:
            await query.message.answer(exc.user_message)
        except Exception:
            logger.exception("Error resetting Telegram conversation via button")
            await query.message.answer("Could not reset your conversation right now.")

    @router.message(F.text)
    async def handle_text(message: Message) -> None:
        await process_user_prompt(
            message,
            api_client=api_client,
            guard=guard,
            max_message_length=max_message_length,
        )

    @router.message()
    async def handle_unsupported(message: Message) -> None:
        await message.answer(
            "Sorry, I currently support text messages only. "
            "Please send your question as text (upload documents inside the NexoraAI web app)."
        )

    return router
