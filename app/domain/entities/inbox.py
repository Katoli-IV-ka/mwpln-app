from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class InboxKind(StrEnum):
    TEXT = "text"
    VOICE_TRANSCRIPT = "voice_transcript"
    IMAGE = "image"


class InboxStatus(StrEnum):
    PENDING = "pending"
    DEFERRED = "deferred"
    DELETION_PENDING = "deletion_pending"
    CONVERTED_TO_TASK = "converted_to_task"
    SAVED_AS_NOTE = "saved_as_note"
    REMINDER_CREATED = "reminder_created"
    DELETED = "deleted"


@dataclass(frozen=True)
class InboxAttachment:
    id: int | None
    item_id: int
    filename: str
    mime_type: str
    content_bytes: bytes
    note_id: int | None = None


@dataclass(frozen=True)
class InboxItem:
    id: int | None
    user_id: int
    kind: InboxKind
    content: str | None
    status: InboxStatus = InboxStatus.PENDING
    created_at: datetime | None = None
    delete_after: datetime | None = None
    task_id: int | None = None
    note_id: int | None = None
    reminder_id: int | None = None
    attachments: tuple[InboxAttachment, ...] = field(default_factory=tuple)
