from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from app.domain.entities.inbox import InboxItem
from app.domain.entities.note import Note
from app.domain.entities.reminder import Reminder
from app.domain.entities.task import Task
from app.infrastructure.database.repositories.inbox_repo import InboxRepo
from app.infrastructure.database.repositories.note_repo import NoteRepo
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.database.repositories.reminder_repo import ReminderRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo


class InboxTriageUseCase:
    def __init__(
        self,
        task_repo: TaskRepo,
        note_repo: NoteRepo,
        reminder_repo: ReminderRepo,
        inbox_repo: InboxRepo,
        note_notion_config_repo: NoteNotionConfigRepo | None = None,
    ) -> None:
        self._tasks = task_repo
        self._notes = note_repo
        self._reminders = reminder_repo
        self._inbox = inbox_repo
        self._note_notion_config = note_notion_config_repo

    async def save_as_task(self, user_id: int, item_id: int, title: str) -> Task | None:
        item = await self._inbox.lock_actionable(user_id, item_id)
        if item is None or not title.strip():
            return None
        task = await self._tasks.create(Task(user_id=user_id, title=title.strip()))
        if task.id is None or not await self._inbox.mark_task(user_id, item_id, task.id):
            raise RuntimeError("Inbox item changed during task conversion")
        return task

    async def save_as_note(
        self, user_id: int, item_id: int, title: str, content: str | None
    ) -> Note | None:
        item = await self._inbox.lock_actionable(user_id, item_id)
        if item is None or not title.strip():
            return None
        note = await self._notes.create_from_item(item, title.strip(), content)
        if (
            note.id is not None
            and self._note_notion_config is not None
            and await self._note_notion_config.get_active(user_id) is not None
        ):
            await self._notes.mark_dirty(user_id, note.id)
            note = replace(note, notion_dirty=True)
        if note.id is None or not await self._inbox.mark_note(user_id, item_id, note.id):
            raise RuntimeError("Inbox item changed during note conversion")
        return note

    async def save_as_reminder(
        self, user_id: int, item_id: int, content: str, scheduled_at: datetime
    ) -> Reminder | None:
        item = await self._inbox.lock_actionable(user_id, item_id)
        if item is None or not content.strip():
            return None
        reminder = await self._reminders.create(user_id, content.strip(), scheduled_at)
        if reminder.id is None or not await self._inbox.mark_reminder(
            user_id, item_id, reminder.id
        ):
            raise RuntimeError("Inbox item changed during reminder conversion")
        return reminder

    async def defer(self, user_id: int, item_id: int) -> InboxItem | None:
        return await self._inbox.defer(user_id, item_id)

    async def start_delete(
        self, user_id: int, item_id: int, now: datetime
    ) -> InboxItem | None:
        return await self._inbox.begin_delete(user_id, item_id, now)
