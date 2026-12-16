from __future__ import annotations

import logging

from app.infrastructure.database.repositories.day_plan_repo import DayPlanRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.domain.entities.day_plan import PlanItem

logger = logging.getLogger(__name__)


class CompletePlanItemUseCase:
    def __init__(self, day_plan_repo: DayPlanRepo, task_repo: TaskRepo) -> None:
        self._day_plan_repo = day_plan_repo
        self._task_repo = task_repo

    async def execute(self, user_id: int, item_id: int) -> PlanItem | None:
        item = await self._day_plan_repo.get_item_by_id(user_id, item_id)
        if item is None:
            logger.warning("PlanItem %d not found", item_id)
            return None

        changed_item = await self._day_plan_repo.toggle_item_completed(user_id, item_id)
        if changed_item is None:
            logger.warning("PlanItem %d disappeared before it could be toggled", item_id)
            return None

        if item.task_id is None:
            return changed_item

        await self._task_repo.set_completed(
            user_id=user_id,
            task_id=item.task_id,
            is_completed=changed_item.is_completed,
        )
        return changed_item
