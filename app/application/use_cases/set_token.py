from __future__ import annotations

import logging

from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.notion.client import NotionClientFactory

logger = logging.getLogger(__name__)


class SetTokenUseCase:
    def __init__(
        self,
        user_repo: UserRepo,
        encryption: TokenEncryption,
        notion_factory: NotionClientFactory,
    ):
        self._user_repo = user_repo
        self._encryption = encryption
        self._notion_factory = notion_factory

    async def validate_and_encrypt(
        self, telegram_id: int, username: str | None, raw_token: str
    ) -> bytes:
        await self._notion_factory.validate_token(raw_token)
        await self._user_repo.get_or_create(telegram_id, username)
        return self._encryption.encrypt(raw_token)
