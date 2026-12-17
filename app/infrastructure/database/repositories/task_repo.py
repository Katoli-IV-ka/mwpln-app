from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.entities.task import Task
from app.infrastructure.database.models import Task as TaskORM


class TaskRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, task: Task) -> Task:
        orm_task = TaskORM(
            user_id=task.user_id,
            title=task.title,
            is_completed=task.is_completed,
            project_id=task.project_id,
            project_name=task.project_name,
            project_emoji=task.project_emoji,
            due_date=task.due_date,
            description=task.description,
            notion_page_id=task.notion_page_id,
            notion_dirty=True,
            notion_project_dirty=task.project_id is not None,
            is_archived=task.is_archived,
        )
        self._session.add(orm_task)
        await self._session.flush()
        if task.project_id is not None:
            await self._session.refresh(orm_task, ["project"])
        return self._orm_to_domain(orm_task)

    async def list_active(self, user_id: int) -> list[Task]:
        stmt = (
            select(TaskORM).options(selectinload(TaskORM.project))
            .where(
                TaskORM.user_id == user_id,
                TaskORM.is_completed.is_(False),
                TaskORM.is_archived.is_(False),
            )
            .order_by(TaskORM.created_at.desc(), TaskORM.id.desc())
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain(item) for item in result.scalars().all()]

    async def list_recently_completed(
        self, user_id: int, since: datetime
    ) -> list[Task]:
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        stmt = (
            select(TaskORM).options(selectinload(TaskORM.project))
            .where(
                TaskORM.user_id == user_id,
                TaskORM.is_completed.is_(True),
                TaskORM.is_archived.is_(False),
                TaskORM.updated_at >= since,
            )
            .order_by(TaskORM.updated_at.desc(), TaskORM.id.desc())
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain(item) for item in result.scalars().all()]

    async def get(self, user_id: int, task_id: int, *, lock=False) -> Task | None:
        orm_task = await self._get_orm(user_id, task_id, lock=lock)
        if orm_task is None:
            return None
        return self._orm_to_domain(orm_task)

    async def list_syncable(self, user_id: int) -> list[Task]:
        stmt = (
            select(TaskORM).options(selectinload(TaskORM.project))
            .where(TaskORM.user_id == user_id, TaskORM.is_archived.is_(False))
            .order_by(TaskORM.id)
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain(item) for item in result.scalars().all()]

    async def archive(self, user_id: int, task_id: int) -> bool:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return False
        orm_task.is_archived = True
        orm_task.notion_dirty = False
        orm_task.notion_project_dirty = False
        await self._session.flush()
        return True

    async def set_completed(
        self, user_id: int, task_id: int, is_completed: bool
    ) -> Task | None:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return None
        orm_task.is_completed = is_completed
        orm_task.notion_dirty = True
        await self._session.flush()
        return self._orm_to_domain(orm_task, include_updated_at=False)

    async def set_project(
        self, user_id: int, task_id: int, project_id: int | None
    ) -> Task | None:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return None
        orm_task.project_id = project_id
        orm_task.project_name = None
        orm_task.project_emoji = None
        orm_task.notion_dirty = True
        orm_task.notion_project_dirty = True
        await self._session.flush()
        return self._orm_to_domain(orm_task, include_updated_at=False)

    async def update_title(
        self, user_id: int, task_id: int, title: str
    ) -> Task | None:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return None
        orm_task.title = title
        orm_task.notion_dirty = True
        await self._session.flush()
        return self._orm_to_domain(orm_task, include_updated_at=False)

    async def update_description(
        self, user_id: int, task_id: int, description: str | None
    ) -> Task | None:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return None
        orm_task.description = description
        orm_task.notion_dirty = True
        await self._session.flush()
        return self._orm_to_domain(orm_task, include_updated_at=False)

    async def update_due_date(
        self, user_id: int, task_id: int, due_date: date | None
    ) -> Task | None:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return None
        orm_task.due_date = due_date
        orm_task.notion_dirty = True
        await self._session.flush()
        return self._orm_to_domain(orm_task, include_updated_at=False)

    async def delete(self, user_id: int, task_id: int) -> bool:
        orm_task = await self._get_orm(user_id, task_id)
        if orm_task is None:
            return False
        await self._session.delete(orm_task)
        await self._session.flush()
        return True

    async def list_project_names(self, user_id: int) -> list[str]:
        stmt = (
            select(TaskORM.project_name)
            .where(
                TaskORM.user_id == user_id,
                TaskORM.project_name.isnot(None),
                TaskORM.is_archived.is_(False),
            )
            .distinct()
            .order_by(TaskORM.project_name)
        )
        result = await self._session.execute(stmt)
        return [name for name in result.scalars().all() if name]

    async def list_all(self, user_id: int) -> list[Task]:
        stmt = (
            select(TaskORM).options(selectinload(TaskORM.project))
            .where(TaskORM.user_id == user_id, TaskORM.is_archived.is_(False))
            .order_by(TaskORM.created_at.desc(), TaskORM.id.desc())
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain(item) for item in result.scalars().all()]

    async def list_by_ids(self, user_id: int, task_ids: list[int]) -> list[Task]:
        if not task_ids:
            return []
        stmt = (
            select(TaskORM).options(selectinload(TaskORM.project))
            .where(
                TaskORM.user_id == user_id,
                TaskORM.id.in_(task_ids),
                TaskORM.is_archived.is_(False),
            )
            .order_by(TaskORM.id)
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain(item) for item in result.scalars().all()]

    async def detach_notion_pages(self, user_id: int, task_ids: list[int]) -> None:
        if not task_ids:
            return
        await self._session.execute(
            update(TaskORM)
            .where(TaskORM.user_id == user_id, TaskORM.id.in_(task_ids))
            .values(
                notion_page_id=None,
                notion_dirty=False,
                notion_last_synced_at=None,
            )
        )

    async def count_with_projects(
        self, user_id: int, project_ids: set[int], *, only_synced: bool
    ) -> int:
        if not project_ids:
            return 0
        conditions = [TaskORM.user_id == user_id, TaskORM.project_id.in_(project_ids)]
        if only_synced:
            conditions.append(TaskORM.notion_page_id.isnot(None))
        result = await self._session.execute(select(func.count()).where(*conditions))
        return int(result.scalar_one())

    async def mark_projects_dirty(
        self, user_id: int, project_ids: set[int], *, only_synced: bool = True
    ) -> int:
        if not project_ids:
            return 0
        conditions = [TaskORM.user_id == user_id, TaskORM.project_id.in_(project_ids)]
        if only_synced:
            conditions.append(TaskORM.notion_page_id.isnot(None))
        result = await self._session.execute(
            update(TaskORM).where(*conditions).values(notion_dirty=True, notion_project_dirty=True)
        )
        return result.rowcount or 0

    async def list_dirty(self, user_id: int) -> list[Task]:
        """Задачи, чьи локальные изменения ещё не доехали до Notion."""
        stmt = (
            select(TaskORM).options(selectinload(TaskORM.project))
            .where(
                TaskORM.user_id == user_id,
                TaskORM.notion_dirty.is_(True),
                TaskORM.is_archived.is_(False),
            )
            .order_by(TaskORM.id)
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain(item) for item in result.scalars().all()]

    async def get_by_notion_page_id(
        self, user_id: int, notion_page_id: str, *, include_archived: bool = False
    ) -> Task | None:
        conditions = [TaskORM.user_id == user_id, TaskORM.notion_page_id == notion_page_id]
        if not include_archived:
            conditions.append(TaskORM.is_archived.is_(False))
        stmt = select(TaskORM).options(selectinload(TaskORM.project)).where(*conditions)
        result = await self._session.execute(stmt)
        orm_task = result.scalar_one_or_none()
        if orm_task is None:
            return None
        return self._orm_to_domain(orm_task)

    async def mark_synced(
        self,
        user_id: int,
        task_id: int,
        notion_page_id: str | None = None,
        *,
        project_synced: bool = False,
    ) -> None:
        orm_task = await self._get_orm(user_id, task_id, include_archived=True)
        if orm_task is None:
            return
        if notion_page_id:
            orm_task.notion_page_id = notion_page_id
        orm_task.notion_dirty = False
        if project_synced:
            orm_task.notion_project_dirty = False
        orm_task.notion_last_synced_at = datetime.now(timezone.utc)
        await self._session.flush()

    async def apply_remote(
        self,
        user_id: int,
        task_id: int,
        title: str,
        is_completed: bool,
        project_name: str | None,
        project_emoji: str | None,
        due_date: date | None,
        description: str | None = None,
        project_id: int | None = None,
    ) -> None:
        """Применяет изменение, пришедшее из Notion.

        Задача НЕ помечается грязной: источник изменения — Notion,
        отправлять его обратно незачем.
        """
        orm_task = await self._get_orm(user_id, task_id, include_archived=True)
        if orm_task is None:
            return
        orm_task.title = title
        orm_task.is_completed = is_completed
        orm_task.project_name = project_name
        orm_task.project_emoji = project_emoji
        orm_task.project_id = project_id
        orm_task.is_archived = False
        orm_task.due_date = due_date
        orm_task.description = description
        orm_task.notion_dirty = False
        orm_task.notion_project_dirty = False
        orm_task.notion_last_synced_at = datetime.now(timezone.utc)
        await self._session.flush()

    async def _get_orm(
        self, user_id: int, task_id: int, *, include_archived: bool = False, lock=False
    ) -> TaskORM | None:
        conditions = [TaskORM.user_id == user_id, TaskORM.id == task_id]
        if not include_archived:
            conditions.append(TaskORM.is_archived.is_(False))
        stmt = select(TaskORM).options(selectinload(TaskORM.project)).where(*conditions)
        if lock:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    def _orm_to_domain(
        self, orm_task: TaskORM, *, include_updated_at: bool = True
    ) -> Task:
        return Task(
            id=orm_task.id,
            user_id=orm_task.user_id,
            title=orm_task.title,
            is_completed=orm_task.is_completed,
            project_id=orm_task.project_id,
            project_name=(
                orm_task.project.name
                if orm_task.project is not None
                else orm_task.project_name
            ),
            project_emoji=orm_task.project_emoji,
            due_date=orm_task.due_date,
            description=orm_task.description,
            created_at=orm_task.created_at,
            updated_at=orm_task.updated_at if include_updated_at else None,
            notion_page_id=orm_task.notion_page_id,
            notion_last_synced_at=orm_task.notion_last_synced_at,
            notion_dirty=orm_task.notion_dirty,
            notion_project_dirty=getattr(orm_task, "notion_project_dirty", False),
            is_archived=getattr(orm_task, "is_archived", False),
        )
