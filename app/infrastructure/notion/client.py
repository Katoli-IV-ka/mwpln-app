from __future__ import annotations

import logging

from notion_client import AsyncClient

from app.domain.exceptions import NotionAuthError

logger = logging.getLogger(__name__)


class NotionClientFactory:
    def __init__(self, timeout: float = 30.0, notion_version: str = "2025-09-03"):
        self._timeout = timeout
        self._notion_version = notion_version

    def create(self, token: str) -> AsyncClient:
        timeout_ms = int(self._timeout * 1000)
        try:
            client = AsyncClient(
                auth=token,
                timeout_ms=timeout_ms,
                notion_version=self._notion_version,
            )
        except TypeError:
            # Older notion-client versions may not accept notion_version argument.
            client = AsyncClient(auth=token, timeout_ms=timeout_ms)

        # Enforce API version regardless of notion-client defaults.
        client.client.headers["Notion-Version"] = self._notion_version
        return client

    async def validate_token(self, token: str) -> bool:
        client = self.create(token)
        try:
            await client.users.me()
            return True
        except Exception as e:
            logger.warning("Token validation failed: %s", type(e).__name__)
            raise NotionAuthError(str(e)) from e
        finally:
            await client.aclose()
