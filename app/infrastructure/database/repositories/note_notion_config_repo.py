from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.note_notion_config import NoteNotionConfig
from app.infrastructure.database.models import NoteNotionConfig as NoteNotionConfigORM


class NoteNotionConfigRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active(self, user_id: int) -> NoteNotionConfig | None:
        row = await self._get_row(user_id)
        return self._to_domain(row) if row and row.is_active else None

    async def save(
        self, user_id: int, database_id: str, title_field: str, content_field: str
    ) -> NoteNotionConfig:
        row = await self._get_row(user_id)
        if row is None:
            row = NoteNotionConfigORM(
                user_id=user_id,
                database_id=database_id,
                title_field=title_field,
                content_field=content_field,
                is_active=True,
            )
            self._session.add(row)
        else:
            row.database_id = database_id
            row.title_field = title_field
            row.content_field = content_field
            row.is_active = True
        await self._session.flush()
        return self._to_domain(row)

    async def deactivate(self, user_id: int) -> None:
        row = await self._get_row(user_id)
        if row is not None:
            row.is_active = False
            await self._session.flush()

    async def has_active_config(self, user_id: int) -> bool:
        return await self.get_active(user_id) is not None

    async def list_active(self) -> list[NoteNotionConfig]:
        stmt = select(NoteNotionConfigORM).where(NoteNotionConfigORM.is_active.is_(True))
        return [self._to_domain(row) for row in (await self._session.execute(stmt)).scalars()]

    async def touch_last_synced(self, user_id: int) -> None:
        row = await self._get_row(user_id)
        if row is not None:
            row.last_synced_at = datetime.now(timezone.utc)
            await self._session.flush()

    async def _get_row(self, user_id: int) -> NoteNotionConfigORM | None:
        stmt = select(NoteNotionConfigORM).where(NoteNotionConfigORM.user_id == user_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    def _to_domain(row: NoteNotionConfigORM) -> NoteNotionConfig:
        return NoteNotionConfig(
            id=row.id,
            user_id=row.user_id,
            database_id=row.database_id,
            title_field=row.title_field,
            content_field=row.content_field,
            is_active=row.is_active,
            last_synced_at=row.last_synced_at,
        )
