from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import SetupSession


class SetupSessionRepo:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_or_create(self, user_id: int) -> SetupSession:
        stmt = select(SetupSession).where(SetupSession.user_id == user_id)
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            row = SetupSession(user_id=user_id, state="started", data_json={})
            self._session.add(row)
            await self._session.flush()
        return row

    async def update(self, session: SetupSession) -> None:
        await self._session.flush()

    async def delete(self, user_id: int) -> None:
        stmt = delete(SetupSession).where(SetupSession.user_id == user_id)
        await self._session.execute(stmt)
