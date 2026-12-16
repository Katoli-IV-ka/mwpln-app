from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ReminderStatus(StrEnum):
    SCHEDULED = "scheduled"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    FAILED = "failed"


@dataclass(frozen=True)
class Reminder:
    id: int | None
    user_id: int
    content: str
    scheduled_at: datetime
    status: ReminderStatus = ReminderStatus.SCHEDULED
    next_attempt_at: datetime | None = None
    attempt_count: int = 0
