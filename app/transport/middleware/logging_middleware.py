from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

logger = logging.getLogger(__name__)

def message_action(text: str | None) -> str:
    if not text:
        return "message"
    stripped = text.lstrip()
    if not stripped.startswith("/"):
        return "message"
    return stripped.split(maxsplit=1)[0]


class LoggingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Update):
            user_id = None
            action = "unknown"
            if event.message and event.message.from_user:
                user_id = event.message.from_user.id
                action = message_action(event.message.text)
            elif event.callback_query and event.callback_query.from_user:
                user_id = event.callback_query.from_user.id
                action = f"callback:{event.callback_query.data}"

            logger.debug("Update from user=%s action=%s", user_id, action)

        return await handler(event, data)
