from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class User:
    telegram_id: int
    username: str | None = None
    created_at: datetime | None = None
