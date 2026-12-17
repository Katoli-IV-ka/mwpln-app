from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.project_mapping import ProjectMapping
from app.domain.exceptions import ProjectMappingConflict
from app.infrastructure.database.models import ProjectNotionMapping


class ProjectMappingRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_for_config(self, config_id: int) -> list[ProjectMapping]:
        result = await self._session.execute(
            select(ProjectNotionMapping).where(ProjectNotionMapping.config_id == config_id)
        )
        return [self._to_domain(item) for item in result.scalars()]

    async def removed_page_ids(self, config_id: int) -> set[str]:
        result = await self._session.execute(text("""
            SELECT page_id FROM assistant.removed_project_pages WHERE config_id = :config
        """), {"config": config_id})
        return set(result.scalars())

    async def get(self, project_id: int, config_id: int) -> ProjectMapping | None:
        item = await self._get(project_id, config_id)
        return self._to_domain(item) if item else None

    async def upsert(
        self, project_id: int, config_id: int, page_id: str | None
    ) -> ProjectMapping:
        if page_id:
            conflict = await self._session.execute(
                select(ProjectNotionMapping.id).where(
                    ProjectNotionMapping.config_id == config_id,
                    ProjectNotionMapping.notion_project_page_id == page_id,
                    ProjectNotionMapping.project_id != project_id,
                )
            )
            if conflict.scalar_one_or_none() is not None:
                raise ProjectMappingConflict()
        item = await self._get(project_id, config_id)
        if item is None:
            item = ProjectNotionMapping(
                project_id=project_id,
                config_id=config_id,
                notion_project_page_id=page_id,
            )
            self._session.add(item)
        else:
            item.notion_project_page_id = page_id
            item.name_dirty = False
        await self._session.flush()
        return self._to_domain(item)

    async def get_page_id(self, project_id: int | None, config_id: int) -> str | None:
        if project_id is None:
            return None
        item = await self._get(project_id, config_id)
        return item.notion_project_page_id if item else None

    async def find_project_id(self, config_id: int, page_id: str | None) -> int | None:
        if not page_id:
            return None
        result = await self._session.execute(
            select(ProjectNotionMapping.project_id).where(
                ProjectNotionMapping.config_id == config_id,
                ProjectNotionMapping.notion_project_page_id == page_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_dirty_names(self, config_id: int) -> list[ProjectMapping]:
        result = await self._session.execute(
            select(ProjectNotionMapping)
            .where(
                ProjectNotionMapping.config_id == config_id,
                ProjectNotionMapping.name_dirty.is_(True),
                ProjectNotionMapping.notion_project_page_id.isnot(None),
            )
            .order_by(ProjectNotionMapping.id)
        )
        return [self._to_domain(item) for item in result.scalars().all()]

    async def mark_name_synced(self, project_id: int, config_id: int) -> None:
        item = await self._get(project_id, config_id)
        if item is None:
            return
        item.name_dirty = False
        await self._session.flush()

    async def _get(
        self, project_id: int, config_id: int
    ) -> ProjectNotionMapping | None:
        result = await self._session.execute(
            select(ProjectNotionMapping).where(
                ProjectNotionMapping.project_id == project_id,
                ProjectNotionMapping.config_id == config_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _to_domain(item: ProjectNotionMapping) -> ProjectMapping:
        return ProjectMapping(
            project_id=item.project_id,
            config_id=item.config_id,
            notion_project_page_id=item.notion_project_page_id,
            name_dirty=item.name_dirty,
        )
