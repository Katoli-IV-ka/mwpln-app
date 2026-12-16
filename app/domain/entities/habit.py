from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Habit:
    user_id: int
    name: str
    tracking_type: str  # boolean | number | duration
    tracking_mode: str  # single_entry | daily_accumulator
    id: int | None = None
    emoji: str | None = None
    status: str = "active"
    primary_metric_name: str | None = None
    primary_unit: str | None = None
    goal_type: str = "optional"
    goal_target: int | None = None
    config: dict = field(default_factory=dict)
    is_completed: bool = False


@dataclass
class HabitLog:
    user_id: int
    habit_id: int
    log_date: date
    id: int | None = None
    status: str = "in_progress"
    primary_value: int | None = None
    primary_unit: str | None = None
    text_value: str | None = None


@dataclass
class HabitDashboard:
    user_id: int
    dashboard_date: date
    chat_id: int
    message_id: int
    id: int | None = None
