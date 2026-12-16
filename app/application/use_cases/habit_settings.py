from __future__ import annotations

from app.domain.entities.habit import Habit
from app.domain.exceptions import BotDomainError
from app.infrastructure.database.repositories.habit_repo import HabitRepo

DEFAULT_QUICK_ADD_VALUES = [5, 10, 20]


class HabitSettingsUseCase:
    _TRACKING_TYPES = {"boolean", "number", "duration"}
    _TRACKING_MODES = {"single_entry", "daily_accumulator"}
    _GOAL_TYPES = {"daily", "weekly_count", "monthly_count", "optional"}

    def __init__(self, habit_repo: HabitRepo) -> None:
        self._habit_repo = habit_repo

    async def list_habits(self, user_id: int) -> list[Habit]:
        return await self._habit_repo.list_active(user_id)

    async def list_manageable(self, user_id: int) -> list[Habit]:
        return await self._habit_repo.list_manageable(user_id)

    async def toggle_active(self, user_id: int, habit_id: int) -> Habit | None:
        habit = await self._habit_repo.get_habit(user_id, habit_id)
        if habit is None or habit.status == "archived":
            return None
        return await self._habit_repo.set_status(
            user_id, habit_id, "disabled" if habit.status == "active" else "active"
        )

    async def create_habit(self, user_id: int, data: dict) -> Habit:
        return await self._habit_repo.create_habit(self._validated_habit(user_id, data))

    def _validated_habit(self, user_id: int, data: dict, *, status: str = "active") -> Habit:
        name = str(data.get("name") or "").strip()
        if not name:
            raise BotDomainError("Название привычки обязательно.")

        tracking_type = str(data.get("tracking_type") or "").strip()
        if tracking_type not in self._TRACKING_TYPES:
            raise BotDomainError("Неизвестный тип трекинга привычки.")

        tracking_mode = str(data.get("tracking_mode") or "").strip()
        if tracking_mode not in self._TRACKING_MODES:
            raise BotDomainError("Неизвестный режим логирования привычки.")

        goal_type = str(data.get("goal_type") or "optional").strip()
        if goal_type not in self._GOAL_TYPES:
            raise BotDomainError("Неизвестная регулярность привычки.")

        goal_target = data.get("goal_target")
        if goal_type in {"weekly_count", "monthly_count"} and not goal_target:
            raise BotDomainError("Цель обязательна для такой регулярности.")

        config = dict(data.get("config") or {})
        if tracking_type != "boolean":
            # Быстрые значения — необязательный шаг визарда; без них
            # у привычки-значения не было бы кнопок на дашборде.
            config["quick_add_values"] = list(
                data.get("quick_add_values") or DEFAULT_QUICK_ADD_VALUES
            )

        habit = Habit(
            user_id=user_id,
            name=name,
            emoji=data.get("emoji"),
            tracking_type=tracking_type,
            tracking_mode=tracking_mode,
            primary_metric_name=data.get("primary_metric_name"),
            primary_unit=data.get("primary_unit"),
            goal_type=goal_type,
            goal_target=int(goal_target) if goal_target is not None else None,
            config=config,
            status=status,
        )
        return habit

    async def update_habit(self, user_id: int, habit_id: int, data: dict) -> Habit | None:
        existing = await self._habit_repo.get_habit(user_id, habit_id)
        if existing is None:
            return None
        candidate = self._validated_habit(user_id, data, status=existing.status)
        return await self._habit_repo.update_habit(user_id, habit_id, candidate)

    async def archive_habit(self, user_id: int, habit_id: int) -> None:
        await self._habit_repo.archive_habit(user_id, habit_id)
