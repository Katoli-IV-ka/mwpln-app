from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.entities.field_mapping import FieldMapping
from app.domain.entities.notion_config import NotionConfig as DomainConfig
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType
from app.infrastructure.database.models import NotionConfig, NotionFieldMapping


class ConfigRepo:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_active_config(self, user_id: int, *, include_pending: bool = False) -> DomainConfig | None:
        stmt = (
            select(NotionConfig)
            .where(
                NotionConfig.user_id == user_id,
                NotionConfig.is_active.is_(True),
            )
            .options(selectinload(NotionConfig.field_mappings))
            .limit(1)
        )
        if not include_pending:
            stmt = stmt.where(NotionConfig.sync_ready.is_(True))
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return self._to_domain(row)

    async def list_all_active(self) -> list[DomainConfig]:
        """Активные конфигурации всех пользователей — для фонового опроса."""
        stmt = (
            select(NotionConfig)
            .where(NotionConfig.is_active.is_(True), NotionConfig.sync_ready.is_(True))
            .options(selectinload(NotionConfig.field_mappings))
        )
        result = await self._session.execute(stmt)
        return [self._to_domain(row) for row in result.scalars().all()]

    async def touch_last_synced(self, config_id: int) -> None:
        stmt = (
            update(NotionConfig)
            .where(NotionConfig.id == config_id)
            .values(last_synced_at=datetime.now(timezone.utc))
        )
        await self._session.execute(stmt)

    async def deactivate_all(self, user_id: int) -> None:
        stmt = (
            update(NotionConfig)
            .where(NotionConfig.user_id == user_id)
            .values(is_active=False)
        )
        await self._session.execute(stmt)

    async def save_config(
        self,
        user_id: int,
        database_id: str,
        mappings: list[FieldMapping],
        *,
        sync_ready: bool = True,
    ) -> DomainConfig:
        stmt = (
            select(NotionConfig)
            .where(
                NotionConfig.user_id == user_id,
                NotionConfig.database_id == database_id,
            )
            .limit(1)
        )
        result = await self._session.execute(stmt)
        config = result.scalar_one_or_none()

        if config is None:
            config = NotionConfig(
                user_id=user_id,
                database_id=database_id,
                is_active=True,
                sync_ready=sync_ready,
            )
            self._session.add(config)
            await self._session.flush()
        else:
            config.is_active = True
            config.sync_ready = sync_ready
            await self._session.execute(
                delete(NotionFieldMapping).where(
                    NotionFieldMapping.config_id == config.id
                )
            )
            await self._session.flush()

        for m in mappings:
            mapping = NotionFieldMapping(
                config_id=config.id,
                role=m.role.value,
                field_name=m.field_name,
                field_type=m.field_type.value,
                extra_config=m.extra_config if m.extra_config else None,
            )
            self._session.add(mapping)
        await self._session.flush()

        return self._to_domain(config, mappings)

    async def get_by_id(self, user_id: int, config_id: int) -> DomainConfig | None:
        stmt = (
            select(NotionConfig)
            .where(NotionConfig.user_id == user_id, NotionConfig.id == config_id)
            .options(selectinload(NotionConfig.field_mappings))
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return self._to_domain(row) if row is not None else None

    async def set_sync_ready(self, config_id: int, ready: bool) -> None:
        await self._session.execute(
            update(NotionConfig)
            .where(NotionConfig.id == config_id)
            .values(sync_ready=ready)
        )

    @staticmethod
    def _to_domain(
        row: NotionConfig, mappings: list[FieldMapping] | None = None
    ) -> DomainConfig:
        if mappings is None:
            mappings = [
                FieldMapping(
                    role=FieldRole(fm.role),
                    field_name=fm.field_name,
                    field_type=NotionFieldType(fm.field_type),
                    extra_config=fm.extra_config or {},
                )
                for fm in row.field_mappings
            ]
        return DomainConfig(
            id=row.id,
            user_id=row.user_id,
            database_id=row.database_id,
            is_active=row.is_active,
            sync_ready=row.sync_ready,
            last_synced_at=row.last_synced_at,
            field_mappings=mappings,
        )
