from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from app.transport.input_lifecycle import cancel_input

_COMMAND = re.compile(r"^/[A-Za-z0-9_]+(?:@[A-Za-z0-9_]+)?(?:\s|$)")


def is_command_text(text: str | None) -> bool:
    return bool(text and _COMMAND.match(text))


class CommandPriorityMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if is_command_text(getattr(event, "text", None)):
            state = data.get("state")
            if state is not None and await state.get_state() is not None:
                await cancel_input(event.bot, state)
        return await handler(event, data)
