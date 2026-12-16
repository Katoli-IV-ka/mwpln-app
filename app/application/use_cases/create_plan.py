from __future__ import annotations

from datetime import date

from app.domain.entities.day_plan import DayPlan
from app.application.use_cases.prepare_plan import PreparePlanUseCase
from app.infrastructure.database.repositories.day_plan_repo import DayPlanRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.llm.plan_processor import PlanProcessor


class CreatePlanUseCase:
    def __init__(
        self,
        task_repo: TaskRepo,
        day_plan_repo: DayPlanRepo,
        plan_processor: PlanProcessor,
        profile_repo: ProfileRepo,
    ) -> None:
        self._day_plan_repo = day_plan_repo
        self._prepare_plan = PreparePlanUseCase(
            task_repo=task_repo,
            plan_processor=plan_processor,
            profile_repo=profile_repo,
        )

    async def execute(self, user_id: int, raw_plan: str, plan_date: date) -> DayPlan:
        plan = await self._prepare_plan.execute(user_id, raw_plan, plan_date)
        await self._day_plan_repo.save_plan(plan)
        return plan
