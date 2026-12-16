from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import UserToken


class TokenRepo:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def save_token(self, user_id: int, encrypted_token: bytes) -> None:
        stmt = select(UserToken).where(UserToken.user_id == user_id)
        result = await self._session.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing:
            existing.encrypted_token = encrypted_token
        else:
            token = UserToken(user_id=user_id, encrypted_token=encrypted_token)
            self._session.add(token)
        await self._session.flush()

    async def get_token(self, user_id: int) -> bytes | None:
        stmt = select(UserToken.encrypted_token).where(UserToken.user_id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def delete_token(self, user_id: int) -> None:
        stmt = delete(UserToken).where(UserToken.user_id == user_id)
        await self._session.execute(stmt)
