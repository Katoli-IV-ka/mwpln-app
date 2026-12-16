from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ImportBatchStatus = Literal[
    "awaiting_decision", "running", "partial", "completed", "rejected"
]
ImportItemStatus = Literal["pending", "succeeded", "failed", "skipped"]


@dataclass(frozen=True)
class NotionImportBatch:
    id: int
    user_id: int
    config_id: int
    mode: str
    status: ImportBatchStatus


@dataclass(frozen=True)
class NotionImportItem:
    id: int
    batch_id: int
    task_id: int
    status: ImportItemStatus
    notion_page_id: str | None = None
