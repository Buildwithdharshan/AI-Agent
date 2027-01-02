"""Standalone entrypoint for running the NexoraAI Telegram bot via long polling."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramUnauthorizedError

from telegram_bot.api_client import NexoraApiClient
from telegram_bot.config import TelegramBotSettings, get_bot_settings
from telegram_bot.dedup import MessageGuard
from telegram_bot.handlers import create_telegram_router

logger = logging.getLogger("nexora.telegram_bot")


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, (level or "INFO").upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


def build_dispatcher(
    *,
    settings: TelegramBotSettings,
    api_client: NexoraApiClient,
) -> Dispatcher:
    dp = Dispatcher()
    guard = MessageGuard(cooldown_seconds=settings.telegram_rate_limit_seconds)
    router = create_telegram_router(
        api_client=api_client,
        guard=guard,
        frontend_url=settings.safe_frontend_url,
        max_message_length=settings.telegram_max_message_length,
    )
    dp.include_router(router)
    return dp


async def run_bot(settings: TelegramBotSettings | None = None) -> int:
    cfg = settings or get_bot_settings()
    _configure_logging(cfg.log_level)

    logger.info("Telegram bot starting...")

    if not cfg.telegram_enabled:
        logger.warning("TELEGRAM_ENABLED is false. Set TELEGRAM_ENABLED=true in .env to start polling.")
        return 0

    token = cfg.bot_token_value
    if not token:
        logger.error("TELEGRAM_BOT_TOKEN is missing. Generate a token via @BotFather and set it in .env.")
        return 1

    if not cfg.bridge_secret_value:
        logger.error("TELEGRAM_BRIDGE_SECRET is missing. Set a shared secret in .env for backend communication.")
        return 1

    api_client = NexoraApiClient(
        base_url=cfg.api_base_url,
        bridge_secret=cfg.bridge_secret_value,
        timeout_seconds=cfg.telegram_api_timeout_seconds,
    )
    bot = Bot(token=token)
    dp = build_dispatcher(settings=cfg, api_client=api_client)

    try:
        try:
            me = await bot.get_me()
            logger.info("Telegram authentication successful (@%s).", me.username or cfg.telegram_bot_username)
        except TelegramUnauthorizedError:
            logger.error("Telegram authentication failed. Verify TELEGRAM_BOT_TOKEN in .env.")
            return 1

        health = await api_client.check_health()
        status = health.get("status", "unreachable")
        if status == "unreachable":
            logger.warning("NexoraAI API connection status: unreachable (%s). Will retry on incoming messages.", cfg.api_base_url)
        else:
            ollama_ok = bool(health.get("ollama", {}).get("reachable"))
            db_ok = bool(health.get("database", {}).get("connected"))
            logger.info(
                "NexoraAI API connection status: %s (url=%s, db=%s, ollama=%s)",
                status,
                cfg.api_base_url,
                "connected" if db_ok else "down",
                "reachable" if ollama_ok else "unreachable",
            )

        # Remove any leftover webhook before starting long polling for local dev
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("Telegram polling started.")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
        return 0
    finally:
        await api_client.close()
        await bot.session.close()
        logger.info("Telegram bot shut down cleanly.")


def main() -> None:
    try:
        code = asyncio.run(run_bot())
    except KeyboardInterrupt:
        logger.info("Telegram bot stopped by user.")
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
