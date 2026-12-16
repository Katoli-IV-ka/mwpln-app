from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import User


class UserRepo:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_or_create(self, telegram_id: int, username: str | None = None) -> User:
        stmt = select(User).where(User.id == telegram_id)
        result = await self._session.execute(stmt)
        user = result.scalar_one_or_none()
        if user is None:
            user = User(id=telegram_id, username=username)
            self._session.add(user)
            await self._session.flush()
        elif username and user.username != username:
            user.username = username
            await self._session.flush()
        return user
