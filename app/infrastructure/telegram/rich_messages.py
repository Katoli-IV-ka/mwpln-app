from __future__ import annotations

import inspect
from typing import Any

import aiohttp


class RichMessageAPIError(RuntimeError):
    """Telegram Bot API rejected a Rich Message request."""


class RichMessageClient:
    """Direct client for Telegram's Rich Messages Bot API methods."""

    def __init__(
        self,
        token: str,
        session: aiohttp.ClientSession,
        api_base: str = "https://api.telegram.org",
    ) -> None:
        self._url = f"{api_base}/bot{token}"
        self._session = session

    async def send(
        self,
        chat_id: int,
        blocks: list[dict],
        reply_markup: dict | None,
        reply_to_message_id: int | None = None,
    ) -> int:
        result = await self._call(
            "sendRichMessage",
            {
                "chat_id": chat_id,
                "rich_message": {"blocks": blocks},
                "reply_markup": reply_markup,
                "reply_parameters": (
                    {"message_id": reply_to_message_id}
                    if reply_to_message_id is not None
                    else None
                ),
            },
        )
        return int(result["message_id"])

    async def edit(
        self,
        chat_id: int,
        message_id: int,
        blocks: list[dict],
        reply_markup: dict | None,
    ) -> None:
        await self._call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "rich_message": {"blocks": blocks},
                "reply_markup": reply_markup,
            },
        )

    async def _call(self, method: str, payload: dict[str, Any]) -> Any:
        request_payload = {
            key: value for key, value in payload.items() if value is not None
        }

        response_context = self._session.post(
            f"{self._url}/{method}", json=request_payload
        )
        if inspect.isawaitable(response_context):
            response_context = await response_context

        try:
            async with response_context as response:
                response.raise_for_status()
                data = await response.json()
        except aiohttp.ClientResponseError as exc:
            raise RichMessageAPIError(str(exc)) from exc

        if not data.get("ok"):
            description = data.get("description", "Unknown Telegram Bot API error")
            raise RichMessageAPIError(description)

        return data["result"]
