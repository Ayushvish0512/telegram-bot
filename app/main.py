from __future__ import annotations

import logging
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.config import WEBHOOK_PATH, Settings, load_settings
from app.dedupe import UpdateDedupe
from app.models import ContactIn, TelegramUpdate
from app.telegram import (
    TelegramClient,
    TelegramPermanentError,
    TelegramTransientError,
)

logger = logging.getLogger("telegram_bot")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

MAX_BODY_BYTES = 64 * 1024

WELCOME = "Welcome! Send /help to see what I can do."
HELP = 'Commands:\n/start - welcome\n/help - show this help\nSend "Hi" and I\'ll reply "Hello!"'
DEFAULT_REPLY = "Sorry, I didn't understand that. Try /help."
UNKNOWN_COMMAND = "Unknown command. Try /help."


def build_reply(text: str) -> str:
    normalized = " ".join(text.split())
    lowered = normalized.lower()
    if lowered.startswith("/"):
        command = lowered.split()[0].split("@", 1)[0]
        if command == "/start":
            return WELCOME
        if command == "/help":
            return HELP
        return UNKNOWN_COMMAND
    if lowered in {"hi", "hello"}:
        return "Hello!"
    return DEFAULT_REPLY


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    app.state.settings = settings
    app.state.dedupe = UpdateDedupe()
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(limits=limits, timeout=timeout) as http:
        app.state.telegram = TelegramClient(http, settings.bot_token)
        yield


app = FastAPI(
    title="Telegram Bot Backend",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    raw_length = request.headers.get("content-length")
    if raw_length and raw_length.isdigit() and int(raw_length) > MAX_BODY_BYTES:
        return JSONResponse({"detail": "payload too large"}, status_code=413)
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    logger.exception("unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "internal server error"}, status_code=500)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request) -> Response:
    settings: Settings = request.app.state.settings

    received = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not secrets.compare_digest(
        received.encode("utf-8"), settings.webhook_secret.encode("utf-8")
    ):
        logger.warning("webhook rejected: invalid secret token")
        return Response(status_code=401)

    try:
        raw = await request.json()
    except ValueError:
        return JSONResponse({"detail": "invalid JSON"}, status_code=400)

    if not isinstance(raw, dict):
        return JSONResponse({"detail": "invalid update"}, status_code=400)

    try:
        update = TelegramUpdate.model_validate(raw)
    except ValidationError:
        logger.warning("webhook rejected: malformed update")
        return JSONResponse({"detail": "invalid update"}, status_code=400)

    message = update.message
    if message is None or message.text is None:
        return Response(status_code=200)

    user = message.from_
    if user is None or user.is_bot:
        return Response(status_code=200)

    if settings.allowed_user_ids and user.id not in settings.allowed_user_ids:
        logger.info("update %s ignored: user not allowed", update.update_id)
        return Response(status_code=200)

    dedupe: UpdateDedupe = request.app.state.dedupe
    if not dedupe.begin(update.update_id):
        logger.info("update %s ignored: duplicate", update.update_id)
        return Response(status_code=200)

    reply = build_reply(message.text)
    try:
        await request.app.state.telegram.send_message(message.chat.id, reply)
    except TelegramPermanentError:
        dedupe.release(update.update_id)
        logger.warning("update %s rejected by telegram", update.update_id)
        return Response(status_code=200)
    except TelegramTransientError:
        dedupe.release(update.update_id)
        logger.warning("update %s failed transiently", update.update_id)
        return JSONResponse({"detail": "upstream unavailable"}, status_code=502)

    dedupe.commit(update.update_id)
    logger.info("update %s handled", update.update_id)
    return Response(status_code=200)


@app.post("/contact")
async def contact_form(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if settings.contact_chat_id is None:
        logger.warning("contact rejected: TELEGRAM_CHAT_ID not configured")
        return JSONResponse({"ok": False, "error": "not configured"}, status_code=500)

    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "invalid JSON"}, status_code=400)

    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "invalid body"}, status_code=400)

    reason = str(body.get("reason") or "").strip()[:200]
    message = str(body.get("message") or "").strip()[:3500]
    phone = re.sub(r"\D", "", str(body.get("phone") or "").strip()[:20])

    if not message:
        return JSONResponse({"ok": False, "error": "message is required"}, status_code=400)

    if phone and not phone.isdigit():
        return JSONResponse({"ok": False, "error": "invalid phone"}, status_code=400)

    lines = [
        "New enquiry from your website",
        "",
        f"Reason: {reason or 'Not specified'}",
        f"Message: {message}",
        f"WhatsApp: {phone or 'Not provided'}",
        f"Received: {datetime.now(timezone.utc).isoformat()}",
    ]
    text = "\n".join(lines)[:4096]

    try:
        await request.app.state.telegram.send_message(settings.contact_chat_id, text)
    except TelegramPermanentError:
        logger.warning("contact rejected by telegram")
        return JSONResponse({"ok": False, "error": "delivery failed"}, status_code=200)
    except TelegramTransientError:
        logger.warning("contact failed transiently")
        return JSONResponse({"ok": False, "error": "upstream unavailable"}, status_code=502)

    logger.info("contact handled")
    return JSONResponse({"ok": True}, status_code=200)