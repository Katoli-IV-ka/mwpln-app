from __future__ import annotations

from collections import OrderedDict

from app.domain.entities.task import Task
from app.domain.services.task_grouper import filter_incomplete, group_by_project
from app.infrastructure.database.repositories.task_repo import TaskRepo


class GetTasksUseCase:
    def __init__(self, task_repo: TaskRepo) -> None:
        self._task_repo = task_repo

    async def execute(self, user_id: int) -> OrderedDict[str, list[Task]]:
        tasks = await self._task_repo.list_active(user_id)
        return group_by_project(filter_incomplete(tasks))
