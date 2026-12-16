from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

from app.domain.exceptions import BotDomainError
from app.messages import Common

logger = logging.getLogger(__name__)


class ErrorHandlerMiddleware(BaseMiddleware):
    def __init__(self, *, retry_unexpected=False):
        self._retry_unexpected = retry_unexpected

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        try:
            return await handler(event, data)
        except BotDomainError as e:
            logger.warning("Domain error: %s", e)
            await self._reply_error(event, str(e))
        except Exception as e:
            logger.exception("Unhandled error: %s", type(e).__name__)
            if self._retry_unexpected:
                raise
            await self._reply_error(event, Common.UNEXPECTED_ERROR)

    @staticmethod
    async def _reply_error(event: TelegramObject, text: str) -> None:
        message = None
        if isinstance(event, Update):
            if event.message:
                message = event.message
            elif event.callback_query and event.callback_query.message:
                message = event.callback_query.message
        elif hasattr(event, "answer"):
            message = event

        if message and hasattr(message, "answer"):
            try:
                await message.answer(text)
            except Exception:
                pass
