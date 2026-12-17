from __future__ import annotations

import random

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.profile import Project
from app.domain.exceptions import ProjectNameConflict
from app.infrastructure.database.models import (
    Project as ProjectORM,
    ProjectNotionMapping,
    Task,
    User,
)


class ProjectRepo:
    _EMOJI_POOL = ("🚀", "💼", "🌿", "🎯", "🧩", "📚", "🏠", "🎨", "⚙️", "🌊")

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_catalog(self, user_id: int) -> None:
        # FOR NO KEY UPDATE also permits ordinary foreign-key references to the user.
        await self._session.execute(
            select(User.id).where(User.id == user_id).with_for_update(key_share=True)
        )

    async def create(self, user_id: int, name: str) -> Project:
        await self.lock_catalog(user_id)
        cleaned = name.strip()
        if await self._name_taken(user_id, cleaned):
            raise ProjectNameConflict()
        used = set((await self._session.execute(
            select(ProjectORM.emoji).where(ProjectORM.user_id == user_id)
        )).scalars())
        available = [item for item in self._EMOJI_POOL if item not in used]
        emoji = random.SystemRandom().choice(available or list(self._EMOJI_POOL))
        item = ProjectORM(user_id=user_id, name=cleaned, emoji=emoji)
        self._session.add(item)
        await self._session.flush()
        return self._to_domain(item)

    async def list_all(self, user_id: int) -> list[Project]:
        result = await self._session.execute(
            select(ProjectORM).where(ProjectORM.user_id == user_id).order_by(
                ProjectORM.is_archived, ProjectORM.id
            )
        )
        return [self._to_domain(item) for item in result.scalars()]

    async def list_active(self, user_id: int) -> list[Project]:
        result = await self._session.execute(select(ProjectORM).where(
            ProjectORM.user_id == user_id, ProjectORM.is_archived.is_(False)
        ).order_by(ProjectORM.name))
        return [self._to_domain(item) for item in result.scalars()]

    async def list_archived(self, user_id: int) -> list[Project]:
        result = await self._session.execute(
            select(ProjectORM)
            .where(ProjectORM.user_id == user_id, ProjectORM.is_archived.is_(True))
            .order_by(ProjectORM.name)
        )
        return [self._to_domain(item) for item in result.scalars()]

    async def get_active(self, user_id: int, project_id: int) -> Project | None:
        item = await self._get_active(user_id, project_id)
        return self._to_domain(item) if item else None

    async def get(self, user_id: int, project_id: int) -> Project | None:
        item = await self._get_active_or_archived(user_id, project_id)
        return self._to_domain(item) if item else None

    async def find_active_by_name(self, user_id: int, name: str | None) -> Project | None:
        if not name:
            return None
        result = await self._session.execute(
            select(ProjectORM).where(
                ProjectORM.user_id == user_id,
                ProjectORM.is_archived.is_(False),
                ProjectORM.name.ilike(name.strip()),
            )
        )
        item = result.scalar_one_or_none()
        return self._to_domain(item) if item else None

    async def get_many(self, user_id: int, project_ids: set[int]) -> list[Project]:
        if not project_ids:
            return []
        result = await self._session.execute(
            select(ProjectORM).where(
                ProjectORM.user_id == user_id, ProjectORM.id.in_(project_ids)
            )
        )
        return [self._to_domain(item) for item in result.scalars().all()]

    async def rename(self, user_id: int, project_id: int, name: str) -> Project | None:
        await self.lock_catalog(user_id)
        item = await self._get_active_or_archived(user_id, project_id)
        if item is None:
            return None
        cleaned = name.strip()
        if await self._name_taken(user_id, cleaned, excluding_project_id=project_id):
            raise ProjectNameConflict()
        item.name = cleaned
        await self._session.execute(
            update(ProjectNotionMapping)
            .where(ProjectNotionMapping.project_id == project_id)
            .values(name_dirty=True)
        )
        await self._session.flush()
        return self._to_domain(item)

    async def set_emoji(
        self, user_id: int, project_id: int, emoji: str | None
    ) -> Project | None:
        item = await self._get_active_or_archived(user_id, project_id)
        if item is None:
            return None
        item.emoji = emoji
        await self._session.flush()
        return self._to_domain(item)

    async def archive(self, user_id: int, project_id: int) -> bool:
        await self.lock_catalog(user_id)
        item = await self._get_active(user_id, project_id)
        if item is None:
            return False
        item.is_archived = True
        await self._session.flush()
        return True

    async def restore(self, user_id: int, project_id: int) -> bool:
        await self.lock_catalog(user_id)
        item = await self._get_active_or_archived(user_id, project_id)
        if item is None or not item.is_archived:
            return False
        item.is_archived = False
        await self._session.flush()
        return True

    async def delete_with_tasks(self, user_id: int, project_id: int) -> int | None:
        await self.lock_catalog(user_id)
        item = await self._get_active_or_archived(user_id, project_id)
        if item is None:
            return None
        await self._session.execute(text("""
            INSERT INTO assistant.removed_project_pages (config_id, page_id)
            SELECT config_id, notion_project_page_id FROM assistant.project_notion_mappings
            WHERE project_id = :project AND notion_project_page_id IS NOT NULL
            ON CONFLICT DO NOTHING
        """), {"project": project_id})
        result = await self._session.execute(
            update(Task)
            .where(Task.user_id == user_id, Task.project_id == project_id)
            .values(
                project_id=None,
                project_name=None,
                project_emoji=None,
                notion_dirty=True,
                notion_project_dirty=True,
            )
        )
        await self._session.delete(item)
        await self._session.flush()
        return result.rowcount or 0

    async def _get_active(self, user_id: int, project_id: int) -> ProjectORM | None:
        result = await self._session.execute(select(ProjectORM).where(
            ProjectORM.id == project_id, ProjectORM.user_id == user_id,
            ProjectORM.is_archived.is_(False)
        ))
        return result.scalar_one_or_none()

    async def _get_active_or_archived(
        self, user_id: int, project_id: int
    ) -> ProjectORM | None:
        result = await self._session.execute(
            select(ProjectORM).where(
                ProjectORM.id == project_id, ProjectORM.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def _name_taken(
        self, user_id: int, name: str, *, excluding_project_id: int | None = None
    ) -> bool:
        stmt = select(ProjectORM.id).where(
            ProjectORM.user_id == user_id,
            func.lower(ProjectORM.name) == func.lower(name),
        )
        if excluding_project_id is not None:
            stmt = stmt.where(ProjectORM.id != excluding_project_id)
        result = await self._session.execute(stmt)
        return result.first() is not None

    @staticmethod
    def _to_domain(item: ProjectORM) -> Project:
        return Project(
            id=item.id,
            user_id=item.user_id,
            name=item.name,
            is_archived=item.is_archived,
            emoji=item.emoji,
        )
