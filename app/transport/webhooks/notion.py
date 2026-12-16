"""Необязательный вебхук Notion — ускоряет доставку изменений.

Синхронизация полностью работоспособна без него: обязательный механизм —
периодический опрос (`SyncScheduler`). Этот эндпоинт лишь сокращает задержку
с интервала опроса до нескольких секунд.

Подписка создаётся ВРУЧНУЮ в интерфейсе Notion (Notion API не предоставляет
эндпоинта для её создания). Порядок описан в README.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from aiohttp import web

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Notion-Signature"
SIGNATURE_PREFIX = "sha256="


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    """HMAC-SHA256 подписи вебхука, ключ — verification_token подписки.

    Notion присылает подпись в форме `sha256=<hex>`; сравнение
    constant-time, чтобы не давать канала по времени ответа.
    """
    if not signature or not secret:
        return False
    if signature.startswith(SIGNATURE_PREFIX):
        signature = signature[len(SIGNATURE_PREFIX) :]
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode("ascii"), signature.encode("utf-8"))


def make_handler(notion_sync, secret_provider, user_ids_provider):
    """Собирает обработчик вебхука.

    `secret_provider()` -> str | None — verification_token подписки.
    `user_ids_provider()` -> awaitable[list[int]] — чьи задачи синхронизировать.
    Событие Notion не содержит наших идентификаторов, поэтому синхронизируем
    всех пользователей с активной конфигурацией.
    """

    async def handle(request: web.Request) -> web.Response:
        body = await request.read()
        payload = await _safe_json(request)

        # Одноразовый верификационный запрос при создании подписки: Notion
        # присылает verification_token, который пользователь затем вставляет
        # в форму Notion и в переменную окружения бота. Логируем его, потому
        # что другого способа получить токен нет.
        if payload and "verification_token" in payload:
            logger.warning(
                "Notion webhook verification token received: %s — "
                "сохраните его в NOTION_WEBHOOK_SECRET и подтвердите подписку "
                "в интерфейсе Notion",
                payload["verification_token"],
            )
            return web.Response(text="ok")

        secret = secret_provider()
        if not secret:
            logger.warning("Notion webhook called but no verification token stored")
            return web.Response(status=403, text="not configured")

        signature = request.headers.get(SIGNATURE_HEADER, "")
        if not verify_signature(body, signature, secret):
            logger.warning("Notion webhook signature rejected")
            return web.Response(status=401, text="bad signature")

        for user_id in await user_ids_provider():
            notion_sync.schedule_sync(user_id)

        # Отвечаем сразу: Notion не должен ждать, пока мы сходим за данными.
        return web.Response(text="ok")

    return handle


async def _safe_json(request: web.Request) -> dict | None:
    try:
        payload = await request.json()
    except Exception:
        logger.debug("Notion webhook body is not JSON")
        return None
    return payload if isinstance(payload, dict) else None
