from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class SyncMode(StrEnum):
    NORMAL = "normal"
    NOTION = "notion"
    TELEGRAM = "telegram"


@dataclass(frozen=True)
class SyncPreview:
    mode: SyncMode
    create_count: int = 0
    update_count: int = 0
    archive_count: int = 0

    def signature(self) -> tuple[str, int, int, int]:
        return (self.mode.value, self.create_count, self.update_count, self.archive_count)
