from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Note:
    id: int | None
    user_id: int
    title: str
    content: str | None
    created_at: datetime | None = None
    notion_page_id: str | None = None
    notion_dirty: bool = False
    notion_last_synced_at: datetime | None = None


@dataclass(frozen=True)
class NoteAttachment:
    id: int | None
    note_id: int
    filename: str
    mime_type: str
    content_bytes: bytes
    notion_block_id: str | None = None
