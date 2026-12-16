from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

from app.config import NOTION_WEBHOOK_PATH, TELEGRAM_WEBHOOK_PATH, Settings
from app.transport.webhooks.notion import make_handler as make_notion_handler

logger = logging.getLogger(__name__)


async def health(_request: web.Request) -> web.Response:
    """Эндпоинт для healthcheck платформы — без него Railway считает
    контейнер живым только по факту открытого порта."""
    return web.Response(text="ok")


def build_app(
    bot: Bot,
    dispatcher: Dispatcher,
    settings: Settings,
    notion_sync=None,
    notion_secret_provider=None,
    notion_user_ids_provider=None,
) -> web.Application:
    app = web.Application()
    app.router.add_get("/health", health)

    # Вебхук Notion необязателен: без него работает периодический опрос.
    if notion_sync is not None and notion_secret_provider is not None:
        app.router.add_post(
            NOTION_WEBHOOK_PATH,
            make_notion_handler(
                notion_sync, notion_secret_provider, notion_user_ids_provider
            ),
        )

    SimpleRequestHandler(
        dispatcher=dispatcher,
        bot=bot,
        secret_token=settings.telegram_webhook_secret,
    ).register(app, path=TELEGRAM_WEBHOOK_PATH)

    setup_application(app, dispatcher, bot=bot)
    return app
