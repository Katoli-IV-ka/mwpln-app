from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.domain.entities.day_plan import PlanBlock


DraftStatus = Literal["awaiting_input", "awaiting_confirmation"]


@dataclass
class PlanDraft:
    user_id: int
    plan_date: date
    day_label: str
    chat_id: int
    status: DraftStatus = "awaiting_input"
    raw_plan: str | None = None
    source_message_id: int | None = None
    preview_message_id: int | None = None
    revision: int = 0
    blocks: list[PlanBlock] = field(default_factory=list)
    validation_error: str | None = None
    id: int | None = None
