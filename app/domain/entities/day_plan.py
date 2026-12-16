from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal


@dataclass
class PlanItem:
    text: str
    task_id: int | None = None
    is_completed: bool = False
    position: int = 0
    id: int | None = None
    kind: Literal["main", "checkbox"] = "main"
    number: int | None = None
    sub_items: list[str] = field(default_factory=list)


@dataclass
class PlanBlock:
    name: str
    time_label: str | None = None
    items: list[PlanItem] = field(default_factory=list)
    position: int = 0
    id: int | None = None

    def linked_items(self) -> list[PlanItem]:
        return [item for item in self.items if item.task_id]


@dataclass
class DayPlan:
    user_id: int
    plan_date: date
    day_label: str
    blocks: list[PlanBlock] = field(default_factory=list)
    message_id: int | None = None
    id: int | None = None

    def all_items(self) -> list[PlanItem]:
        return [item for block in self.blocks for item in block.items]

    def linked_items(self) -> list[PlanItem]:
        return [item for block in self.blocks for item in block.linked_items()]
