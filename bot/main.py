"""
Telegram Bot entrypoint — Aiogram 3.x
Supports both webhook and long-polling modes.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web

from bot.api_client import api
from bot.config import settings
from bot.handlers import start, tasks, balance, withdrawals
from bot.middleware import BanCheckMiddleware, RateLimitMiddleware, AutoRegisterMiddleware

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


def _build_dispatcher() -> Dispatcher:
    dp = Dispatcher()

    # Register middleware (outer → inner execution order)
    dp.message.middleware(RateLimitMiddleware())
    dp.message.middleware(BanCheckMiddleware())
    dp.message.middleware(AutoRegisterMiddleware())
    dp.callback_query.middleware(RateLimitMiddleware())
    dp.callback_query.middleware(BanCheckMiddleware())

    # Register routers
    dp.include_router(start.router)
    dp.include_router(tasks.router)
    dp.include_router(balance.router)
    dp.include_router(withdrawals.router)

    return dp


async def _on_startup(bot: Bot) -> None:
    logger.info("Bot starting up...")
    await api.start()
    if settings.use_webhook:
        await bot.set_webhook(settings.WEBHOOK_URL, drop_pending_updates=True)
        logger.info("Webhook set: %s", settings.WEBHOOK_URL)


async def _on_shutdown(bot: Bot) -> None:
    logger.info("Bot shutting down...")
    await api.close()
    if settings.use_webhook:
        await bot.delete_webhook()


async def run_polling() -> None:
    """Start the bot in long-polling mode."""
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = _build_dispatcher()
    dp.startup.register(_on_startup)
    dp.shutdown.register(_on_shutdown)

    logger.info("Starting long-polling mode...")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


async def run_webhook() -> None:
    """Start the bot in webhook mode with aiohttp health-check server."""
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = _build_dispatcher()
    dp.startup.register(_on_startup)
    dp.shutdown.register(_on_shutdown)

    # aiohttp app for webhook + health check
    app = web.Application()

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def webhook_handler(request: web.Request) -> web.Response:
        from aiogram.types import Update
        import json

        body = await request.json()
        update = Update.model_validate(body, context={"bot": bot})
        await dp.feed_update(bot=bot, update=update)
        return web.Response(text="ok")

    app.router.add_get("/health", health)
    app.router.add_post("/webhook", webhook_handler)

    # Lifecycle
    async def on_startup_app(_app: web.Application) -> None:
        await _on_startup(bot)

    async def on_shutdown_app(_app: web.Application) -> None:
        await _on_shutdown(bot)
        await bot.session.close()

    app.on_startup.append(on_startup_app)
    app.on_shutdown.append(on_shutdown_app)

    logger.info("Starting webhook mode on %s:%d", settings.WEBHOOK_HOST, settings.WEBHOOK_PORT)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.WEBHOOK_HOST, settings.WEBHOOK_PORT)
    await site.start()

    # Keep running
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main() -> None:
    if settings.use_webhook:
        asyncio.run(run_webhook())
    else:
        asyncio.run(run_polling())


if __name__ == "__main__":
    main()
