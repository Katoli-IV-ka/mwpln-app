"""Telegram and Notion entry points for the assistant hosted by FastAPI."""

import hmac

from aiogram.types import Update
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError

from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.transport.webhooks.notion import verify_signature

router = APIRouter()
MAX_UPDATE_SIZE = 1024 * 1024


async def read_body(request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_UPDATE_SIZE:
            raise HTTPException(413)
        body.extend(chunk)
    return bytes(body)


@router.post("/telegram/webhook", status_code=204)
async def telegram_webhook(request: Request):
    runtime = request.app.state.assistant
    secret = runtime.settings.telegram_webhook_secret if runtime else ""
    given = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not secret:
        raise HTTPException(404)
    if not hmac.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(401)
    try:
        update = Update.model_validate_json(await read_body(request), context={"bot": runtime.bot})
    except ValidationError:
        raise HTTPException(400, "Invalid Telegram update") from None
    await runtime.dispatcher.feed_update(runtime.bot, update)
    return Response(status_code=204)


@router.post("/notion/webhook", status_code=204)
async def notion_webhook(request: Request):
    runtime = request.app.state.assistant
    secret = runtime.settings.notion_webhook_secret if runtime else ""
    if not secret:
        raise HTTPException(404)
    if not verify_signature(await read_body(request), request.headers.get("X-Notion-Signature", ""), secret):
        raise HTTPException(401)
    async with runtime.sessions() as session:
        configs = await ConfigRepo(session).list_all_active()
    for user in {config.user_id for config in configs}:
        runtime.schedule_sync(user)
    return Response(status_code=204)
