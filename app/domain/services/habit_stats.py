from __future__ import annotations

from app.domain.entities.habit import Habit, HabitLog


def parse_accumulator_text(value: str | None) -> list[int]:
    if not value:
        return []

    values: list[int] = []
    for part in value.split("/"):
        part = part.strip()
        if not part:
            continue
        values.append(int(part))
    return values


def append_accumulator_value(log: HabitLog, value: int) -> HabitLog:
    values = parse_accumulator_text(log.text_value)
    values.append(value)
    log.text_value = "/".join(str(item) for item in values)
    log.primary_value = sum(values)
    return log


def count_completed_logs(habit: Habit, logs: list[HabitLog]) -> int:
    return sum(
        1
        for log in logs
        if log.status == "done" or (log.primary_value is not None and log.primary_value > 0)
    )
