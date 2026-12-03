"""
FastAPI application entrypoint — Render + Supabase PostgreSQL ready.
Hosts both the REST API (/api/bot/*, /api/admin/*, /api/owner/*, /health)
and the embedded Aiogram 3 Telegram Bot (/webhook on Render, or polling locally).
No local filesystem storage is used; all persistent state lives in Supabase PostgreSQL.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

load_dotenv()

from .cache import refresh_settings_and_welcome_cache
from .database import _get_core_db, close_pool, init_databases
from .fast_json import dumps_bytes, loads as fast_json_loads
from .routes import admin, bot as bot_routes, owner


class FastJSONResponse(Response):
    """Low-latency JSON response using orjson/ujson when installed (stdlib json fallback)."""

    media_type = "application/json"

    def render(self, content) -> bytes:
        return dumps_bytes(content)

logger = logging.getLogger(__name__)

# Embedded Telegram bot state (populated when BOT_TOKEN is configured)
_tg_bot = None
_tg_dp = None
_tg_update_cls = None
_tg_polling_task: Optional[asyncio.Task] = None
_tg_mode: str = "disabled"


def _resolve_webhook_url() -> str:
    explicit = os.getenv("WEBHOOK_URL", "").strip()
    if explicit:
        return explicit
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip()
    if render_url:
        return f"{render_url.rstrip('/')}/webhook"
    return ""


async def _start_embedded_bot() -> None:
    global _tg_bot, _tg_dp, _tg_update_cls, _tg_polling_task, _tg_mode

    if os.getenv("DISABLE_EMBEDDED_BOT", "").strip().lower() in ("1", "true", "yes"):
        _tg_mode = "disabled"
        return

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        logger.info("[BOT] BOT_TOKEN not set — running backend API only.")
        _tg_mode = "disabled"
        return

    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from aiogram.types import Update

    from bot.api_client import api as bot_api
    from bot.main import _build_dispatcher

    _tg_update_cls = Update

    # Point bot HTTP client to local loopback inside the Render container unless explicitly overridden.
    # When running locally in the same process without a remote API_BASE_URL, enable zero-HTTP direct dispatch.
    port = os.getenv("PORT", "8000").strip() or "8000"
    explicit_api = os.getenv("API_BASE_URL", "").strip()
    api_base = explicit_api or f"http://127.0.0.1:{port}"
    use_direct = (not explicit_api) or ("127.0.0.1" in explicit_api) or ("localhost" in explicit_api)
    bot_api._base = api_base.rstrip("/")
    bot_api.set_embedded(True, direct_dispatch=use_direct)
    await bot_api.start()

    # Pre-warm persistent zero-expiry /start welcome cache from DB so the very first /start is instant
    try:
        db = _get_core_db()
        try:
            rows = db.execute("SELECT key_name, key_value FROM bot_settings").fetchall() or []
            initial_settings = {str(r[0]): ("" if r[1] is None else str(r[1])) for r in rows}
            ver = refresh_settings_and_welcome_cache(initial_settings)
            logger.info("[BOT] Pre-warmed persistent /start welcome cache (version=%s).", ver)
        finally:
            db.close()
    except Exception as exc:
        logger.warning("[BOT] Welcome cache startup pre-warm skipped: %s", exc)

    _tg_bot = Bot(
        token=token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    _tg_dp = _build_dispatcher()

    webhook_url = _resolve_webhook_url()
    webhook_secret = os.getenv("WEBHOOK_SECRET", "").strip() or None

    if webhook_url:
        try:
            await _tg_bot.set_webhook(
                url=webhook_url,
                secret_token=webhook_secret,
                drop_pending_updates=True,
            )
            _tg_mode = "webhook"
            logger.info("[BOT] Telegram webhook configured: %s", webhook_url)
        except Exception as exc:
            _tg_mode = "webhook_error"
            logger.error("[BOT] Failed to set Telegram webhook (%s): %s", webhook_url, exc)
    else:
        _tg_mode = "polling"
        _tg_polling_task = asyncio.create_task(
            _tg_dp.start_polling(_tg_bot, allowed_updates=_tg_dp.resolve_used_update_types())
        )
        logger.info("[BOT] Telegram bot started in long-polling mode.")


async def _stop_embedded_bot() -> None:
    global _tg_bot, _tg_dp, _tg_polling_task

    if _tg_polling_task is not None:
        _tg_polling_task.cancel()
        try:
            await _tg_polling_task
        except asyncio.CancelledError:
            pass
        _tg_polling_task = None

    if _tg_bot is not None:
        try:
            from bot.api_client import api as bot_api
            await bot_api.close()
        except Exception:
            pass
        try:
            await _tg_bot.session.close()
        except Exception:
            pass
        _tg_bot = None
        _tg_dp = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize Supabase PostgreSQL and start embedded Telegram bot on startup."""
    init_databases()
    await _start_embedded_bot()
    try:
        yield
    finally:
        await _stop_embedded_bot()
        close_pool()


app = FastAPI(
    title="Gmail Bot System API",
    description="Backend API & Telegram Bot webhook service backed by Supabase PostgreSQL on Render.",
    version="2.0.0",
    lifespan=lifespan,
    default_response_class=FastJSONResponse,
)

# CORS — allow desktop app and admin tools
cors_raw = os.getenv("CORS_ORIGINS", "*").strip() or "*"
allow_origins = ["*"] if cors_raw == "*" else [o.strip() for o in cors_raw.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=(allow_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount routers
app.include_router(bot_routes.router)
app.include_router(admin.router)
app.include_router(owner.router)


# Pre-encoded health payload (zero per-request JSON serialization, zero DB/network overhead)
_HEALTH_PAYLOAD = {"status": "ok", "service": "gmail-bot-system"}
_HEALTH_JSON_BYTES = dumps_bytes(_HEALTH_PAYLOAD)
_HEALTH_HEADERS = {"Cache-Control": "no-store"}


@app.api_route("/", methods=["GET", "HEAD"])
@app.api_route("/health", methods=["GET", "HEAD"])
@app.api_route("/ping", methods=["GET", "HEAD"])
async def health_check(request: Request):
    """Ultra-lightweight, non-blocking health/ping endpoint for Render, UptimeRobot, and Cron-job.org.
    Returns immediate 200 OK without touching the database pool or blocking the Telegram bot event loop."""
    if request.method == "HEAD":
        return Response(status_code=200, media_type="application/json", headers=_HEALTH_HEADERS)
    return Response(
        content=_HEALTH_JSON_BYTES,
        status_code=200,
        media_type="application/json",
        headers=_HEALTH_HEADERS,
    )


@app.get("/health/db")
def health_check_db():
    """Optional explicit database connectivity check (runs in FastAPI threadpool)."""
    try:
        db = _get_core_db()
        try:
            db.execute("SELECT 1").fetchone()
        finally:
            db.close()
    except Exception as exc:
        logger.error("[HEALTH] Database check failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "error", "database": str(exc), "bot": _tg_mode},
        )
    return {"status": "ok", "database": "ok", "bot": _tg_mode}


@app.post("/webhook")
async def telegram_webhook(request: Request):
    """Receive Telegram Bot updates via Render HTTPS webhook."""
    if _tg_bot is None or _tg_dp is None:
        raise HTTPException(status_code=503, detail="Telegram bot is not enabled on this server.")

    expected_secret = os.getenv("WEBHOOK_SECRET", "").strip()
    if expected_secret:
        received_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if received_secret != expected_secret:
            raise HTTPException(status_code=403, detail="Invalid webhook secret token")

    update_cls = _tg_update_cls
    if update_cls is None:
        from aiogram.types import Update as update_cls

    raw_body = await request.body()
    if hasattr(update_cls, "model_validate_json"):
        update = update_cls.model_validate_json(raw_body, context={"bot": _tg_bot})
    else:
        update = update_cls.model_validate(fast_json_loads(raw_body), context={"bot": _tg_bot})
    await _tg_dp.feed_update(bot=_tg_bot, update=update)
    return {"ok": True}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch-all error handler."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}"},
    )


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0"
    try:
        port = int((os.getenv("PORT") or "8000").strip() or "8000")
    except ValueError:
        port = 8000
    uvicorn.run("backend.main:app", host=host, port=port)
