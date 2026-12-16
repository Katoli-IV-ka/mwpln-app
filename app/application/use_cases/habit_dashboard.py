from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import date, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.domain.entities.habit import Habit, HabitLog
from app.domain.services.habit_stats import append_accumulator_value, count_completed_logs
from app.infrastructure.database.repositories.habit_repo import HabitRepo
from app.messages import Habits as HabitMessages


@dataclass
class HabitDashboardView:
    text: str
    keyboard: InlineKeyboardMarkup | None


@dataclass
class HabitDashboardActionResult:
    answer: str
    selected_habit_id: int | None = None
    pending_value: int = 0


class HabitDashboardUseCase:
    def __init__(self, habit_repo: HabitRepo) -> None:
        self._habit_repo = habit_repo

    async def build_dashboard(
        self,
        user_id: int,
        dashboard_date: date,
        selected_habit_id: int | None = None,
        pending_value: int = 0,
    ) -> HabitDashboardView:
        habits = await self._habit_repo.list_active(user_id)
        if not habits:
            return HabitDashboardView(
                text=HabitMessages.DASHBOARD_EMPTY,
                keyboard=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text=HabitMessages.BUTTON_ADD,
                                callback_data="habit_create_start",
                            )
                        ]
                    ]
                ),
            )

        week_start, week_end = _week_bounds(dashboard_date)
        logs = await self._habit_repo.list_logs_between(user_id, week_start, week_end)
        lines = [f"<b>РУТИНА {_format_date(dashboard_date)}</b>"]
        completion_items: list[str] = []
        value_lines: list[str] = []

        for index, habit in enumerate(habits, start=1):
            daily_log = _find_log(logs, habit, dashboard_date)
            if _is_completion_habit(habit):
                completion_items.append(
                    _format_completion_header_item(index, habit, daily_log)
                )
                continue

            prefix = f"{index}. "
            emoji = f"{habit.emoji} " if habit.emoji else ""
            value_lines.extend(
                [
                    "",
                    f"{prefix}{emoji}<b>{html.escape(habit.name)}</b>",
                    _format_daily_status(habit, daily_log, logs),
                ]
            )

        if completion_items:
            lines.append(" — ".join(completion_items))

        lines.extend(value_lines)

        return HabitDashboardView(
            text="\n".join(lines),
            keyboard=_build_dashboard_keyboard(
                habits,
                selected_habit_id=selected_habit_id,
                pending_value=pending_value,
            ),
        )

    async def apply_action(
        self,
        user_id: int,
        action: str,
        dashboard_date: date,
    ) -> HabitDashboardActionResult:
        parts = action.split(":")
        if parts == ["habit_refresh"]:
            return HabitDashboardActionResult(answer=HabitMessages.TOAST_REFRESHED)
        if parts == ["habit_back"]:
            return HabitDashboardActionResult(answer=HabitMessages.BUTTON_BACK)

        if len(parts) < 2:
            return HabitDashboardActionResult(answer=HabitMessages.ACTION_FAILED)

        command = parts[0]
        try:
            habit_id = int(parts[1])
        except ValueError:
            return HabitDashboardActionResult(answer=HabitMessages.ACTION_FAILED)

        habit = await self._habit_repo.get_habit(user_id, habit_id)
        if not habit:
            return HabitDashboardActionResult(answer=HabitMessages.ACTION_FAILED)

        if command == "habit_select" and len(parts) == 2:
            if _is_completion_habit(habit):
                return await self._toggle_completion_habit(
                    user_id=user_id,
                    habit=habit,
                    dashboard_date=dashboard_date,
                )
            return HabitDashboardActionResult(
                answer=habit.name,
                selected_habit_id=habit_id,
            )

        if command == "habit_value_add" and len(parts) == 4:
            try:
                current_value = int(parts[2])
                add_value = int(parts[3])
            except ValueError:
                return HabitDashboardActionResult(answer=HabitMessages.ACTION_FAILED)
            return HabitDashboardActionResult(
                answer=f"+{add_value}",
                selected_habit_id=habit_id,
                pending_value=current_value + add_value,
            )

        log = await self._habit_repo.get_or_create_log(user_id, habit, dashboard_date)
        if command == "habit_value_save" and len(parts) == 3:
            try:
                value = int(parts[2])
            except ValueError:
                return HabitDashboardActionResult(answer=HabitMessages.ACTION_FAILED)
            append_accumulator_value(log, value)
            log.status = "done"
            await self._habit_repo.save_log(log)
            return HabitDashboardActionResult(answer=HabitMessages.TOAST_SAVED)

        if command == "habit_done" and len(parts) == 2:
            log.status = "done"
            await self._habit_repo.save_log(log)
            return HabitDashboardActionResult(answer=HabitMessages.TOAST_MARKED)

        return HabitDashboardActionResult(answer=HabitMessages.ACTION_FAILED)

    async def _toggle_completion_habit(
        self,
        user_id: int,
        habit: Habit,
        dashboard_date: date,
    ) -> HabitDashboardActionResult:
        log = await self._habit_repo.get_or_create_log(user_id, habit, dashboard_date)
        if log.status == "done":
            await self._habit_repo.delete_log(log)
            return HabitDashboardActionResult(answer=HabitMessages.TOAST_UNMARKED)

        log.status = "done"
        await self._habit_repo.save_log(log)
        return HabitDashboardActionResult(answer=HabitMessages.TOAST_MARKED)


def _week_bounds(day: date) -> tuple[date, date]:
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=6)


def _find_log(logs: list[HabitLog], habit: Habit, log_date: date) -> HabitLog | None:
    return next(
        (
            log
            for log in logs
            if log.habit_id == habit.id and log.log_date == log_date
        ),
        None,
    )


def _format_date(value: date) -> str:
    months = {
        1: "января",
        2: "февраля",
        3: "марта",
        4: "апреля",
        5: "мая",
        6: "июня",
        7: "июля",
        8: "августа",
        9: "сентября",
        10: "октября",
        11: "ноября",
        12: "декабря",
    }
    return f"{value.day} {months[value.month]}"


def _format_completion_header_item(
    index: int,
    habit: Habit,
    daily_log: HabitLog | None,
) -> str:
    item = f"{index}*{html.escape(habit.name)}"
    if daily_log and daily_log.status == "done":
        return f"<s>{item}</s>"
    return item


def _format_daily_status(
    habit: Habit,
    daily_log: HabitLog | None,
    week_logs: list[HabitLog],
) -> str:
    if not daily_log:
        if habit.goal_type == "weekly_count" and habit.goal_target:
            count = count_completed_logs(
                habit, [log for log in week_logs if log.habit_id == habit.id]
            )
            return f"не отмечено · цель {count}/{habit.goal_target} за неделю"
        return "не отмечено"

    if habit.tracking_mode == "daily_accumulator":
        text_value = html.escape(daily_log.text_value or "")
        unit = habit.primary_unit or habit.primary_metric_name or ""
        total = daily_log.primary_value or 0
        suffix = f" {html.escape(unit)}" if unit else ""
        return f"{text_value} · {total}{suffix}".strip()

    if daily_log.primary_value is not None:
        unit = f" {html.escape(daily_log.primary_unit or habit.primary_unit or '')}".rstrip()
        return f"{daily_log.primary_value}{unit}"

    if daily_log.status == "done":
        return "готово"

    return "не отмечено"


def _format_week_status(habit: Habit, logs: list[HabitLog]) -> str:
    name = html.escape(habit.name)
    count = count_completed_logs(habit, logs)
    if habit.goal_type == "weekly_count" and habit.goal_target:
        return f"{name}: {count}/{habit.goal_target}"
    return f"{name}: {count} дней"


def _build_dashboard_keyboard(
    habits: list[Habit],
    selected_habit_id: int | None = None,
    pending_value: int = 0,
) -> InlineKeyboardMarkup | None:
    if selected_habit_id is None:
        return _build_number_keyboard(habits)

    habit = next((item for item in habits if item.id == selected_habit_id), None)
    if not habit or habit.id is None:
        return _build_number_keyboard(habits)

    if _is_value_habit(habit):
        quick_values = habit.config.get("quick_add_values") or [5, 10, 20]
        rows = [
            [
                InlineKeyboardButton(
                    text=f"+{value}",
                    callback_data=(
                        f"habit_value_add:{habit.id}:{pending_value}:{value}"
                    ),
                )
                for value in quick_values[:6]
            ],
            [
                InlineKeyboardButton(
                    text=HabitMessages.BUTTON_BACK,
                    callback_data="habit_back",
                ),
                InlineKeyboardButton(
                    text=f"Сохранить {pending_value}",
                    callback_data=f"habit_value_save:{habit.id}:{pending_value}",
                ),
            ],
        ]
        return InlineKeyboardMarkup(inline_keyboard=rows)

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=HabitMessages.BUTTON_DONE,
                    callback_data=f"habit_done:{habit.id}",
                )
            ]
        ]
    )


def _build_number_keyboard(habits: list[Habit]) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    current_row: list[InlineKeyboardButton] = []
    for index, habit in enumerate(habits, start=1):
        if habit.id is None:
            continue
        current_row.append(
            InlineKeyboardButton(
                text=str(index),
                callback_data=f"habit_select:{habit.id}",
            )
        )
        if len(current_row) == 6:
            rows.append(current_row)
            current_row = []

    if current_row:
        rows.append(current_row)

    if not rows:
        return None
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _is_value_habit(habit: Habit) -> bool:
    return habit.tracking_mode == "daily_accumulator" or habit.tracking_type != "boolean"


def _is_completion_habit(habit: Habit) -> bool:
    return habit.tracking_type == "boolean"
