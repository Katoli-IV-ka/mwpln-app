from __future__ import annotations

from datetime import date

from app.domain.entities.day_plan import DayPlan, PlanBlock, PlanItem
from app.domain.services.plan_parser import ParsedItem, parse_plan
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.llm.plan_processor import PlanProcessor

_WEEKDAY_LABELS = (
    "ПОНЕДЕЛЬНИК",
    "ВТОРНИК",
    "СРЕДА",
    "ЧЕТВЕРГ",
    "ПЯТНИЦА",
    "СУББОТА",
    "ВОСКРЕСЕНЬЕ",
)


def weekday_label(plan_date: date) -> str:
    return _WEEKDAY_LABELS[plan_date.weekday()]


class PreparePlanUseCase:
    def __init__(
        self,
        task_repo: TaskRepo,
        plan_processor: PlanProcessor,
        profile_repo: ProfileRepo,
    ) -> None:
        self._task_repo = task_repo
        self._plan_processor = plan_processor
        self._profile_repo = profile_repo

    async def execute(self, user_id: int, raw_plan: str, plan_date: date) -> DayPlan:
        parsed = parse_plan(raw_plan, weekday_label(plan_date))
        matches = await self._match(user_id, parsed.all_items())
        return DayPlan(
            user_id=user_id,
            plan_date=plan_date,
            day_label=parsed.day_label,
            blocks=[
                PlanBlock(
                    name=block.name,
                    time_label=block.time_label,
                    items=[
                        PlanItem(
                            text=item.text,
                            task_id=matches.get(item.number),
                            kind=item.kind,
                            number=item.number,
                            sub_items=list(item.sub_items),
                        )
                        for item in block.items
                    ],
                )
                for block in parsed.blocks
            ],
        )

    async def _match(
        self, user_id: int, items: list[ParsedItem]
    ) -> dict[int, int | None]:
        if not await self._profile_repo.is_enabled(user_id, "ai"):
            return {}
        tasks = await self._task_repo.list_active(user_id)
        return await self._plan_processor.match_task_ids(
            items,
            [
                {
                    "id": task.id,
                    "title": task.title,
                    "project": task.project_name or "",
                }
                for task in tasks
            ],
        )
