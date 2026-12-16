from __future__ import annotations

from app.domain.entities.task import Task
from app.infrastructure.database.repositories.task_repo import TaskRepo


class TaskActionsUseCase:
    """Мутации одной задачи из карточки в /tasks.

    `sync` необязателен: без Notion бот полностью работоспособен,
    а в тестах его просто не передают.
    """

    def __init__(self, task_repo: TaskRepo, sync=None, project_repo=None) -> None:
        self._task_repo = task_repo
        self._sync = sync
        self._project_repo = project_repo

    async def toggle_completed(self, user_id: int, task_id: int) -> Task | None:
        task = await self._task_repo.get(user_id, task_id)
        if task is None:
            return None
        updated = await self._task_repo.set_completed(
            user_id=user_id, task_id=task_id, is_completed=not task.is_completed
        )
        self._schedule_sync(user_id)
        return updated

    async def rename(self, user_id: int, task_id: int, title: str) -> Task | None:
        cleaned = title.strip()
        if not cleaned:
            return None
        updated = await self._task_repo.update_title(
            user_id=user_id, task_id=task_id, title=cleaned
        )
        self._schedule_sync(user_id)
        return updated

    async def update_description(
        self, user_id: int, task_id: int, description: str | None
    ) -> Task | None:
        updated = await self._task_repo.update_description(
            user_id=user_id, task_id=task_id, description=description
        )
        if updated is not None:
            self._schedule_sync(user_id)
        return updated

    async def update_due_date(
        self, user_id: int, task_id: int, due_date
    ) -> Task | None:
        updated = await self._task_repo.update_due_date(
            user_id=user_id, task_id=task_id, due_date=due_date
        )
        if updated is not None:
            self._schedule_sync(user_id)
        return updated

    async def set_project(
        self, user_id: int, task_id: int, project_id: int | None
    ) -> Task | None:
        if project_id is not None:
            if self._project_repo is None:
                return None
            if await self._project_repo.get_active(user_id, project_id) is None:
                return None
        updated = await self._task_repo.set_project(
            user_id=user_id, task_id=task_id, project_id=project_id
        )
        if updated is not None:
            self._schedule_sync(user_id)
        return updated

    async def delete(self, user_id: int, task_id: int) -> bool:
        # page_id нужно прочитать ДО удаления: после него строки не будет.
        task = await self._task_repo.get(user_id, task_id)
        page_id = task.notion_page_id if task else None

        deleted = await self._task_repo.delete(user_id=user_id, task_id=task_id)
        if deleted and page_id and self._sync is not None:
            self._sync.schedule_archive(user_id, page_id)
        return deleted

    def _schedule_sync(self, user_id: int) -> None:
        if self._sync is not None:
            self._sync.schedule_sync(user_id)
