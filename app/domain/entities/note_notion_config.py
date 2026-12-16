from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class NoteNotionConfig:
    id: int | None
    user_id: int
    database_id: str
    title_field: str
    content_field: str
    is_active: bool = True
    last_synced_at: datetime | None = None
