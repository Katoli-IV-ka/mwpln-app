from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.day_plan_repo import DayPlanRepo
from app.infrastructure.database.repositories.habit_repo import HabitRepo
from app.infrastructure.database.repositories.setup_session_repo import SetupSessionRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.plan_draft_repo import PlanDraftRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.inbox_repo import InboxRepo
from app.infrastructure.database.repositories.note_repo import NoteRepo
from app.infrastructure.database.repositories.reminder_repo import ReminderRepo
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo


class NotionSyncAfterCommit:
    def __init__(self, sync, callbacks):
        self._sync = sync
        self._callbacks = callbacks

    def schedule_sync(self, user_id):
        self._callbacks.append(lambda: self._sync.schedule_sync(user_id))

    def schedule_archive(self, user_id, page_id):
        self._callbacks.append(lambda: self._sync.schedule_archive(user_id, page_id))

    async def sync_user(self, user_id):
        await self._sync.sync_user(user_id)

    async def preview_manual_sync(self, user_id, mode):
        return await self._sync.preview_manual_sync(user_id, mode)

    async def run_manual_sync(self, user_id, mode):
        return await self._sync.run_manual_sync(user_id, mode)


class DbSessionMiddleware(BaseMiddleware):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], *, telegram_updates=False):
        self._session_factory = session_factory
        self._telegram_updates = telegram_updates

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with self._session_factory() as session:
            if self._telegram_updates:
                claimed = await session.execute(text("""
                    INSERT INTO assistant.telegram_updates (id) VALUES (:id)
                    ON CONFLICT DO NOTHING RETURNING id
                """), {"id": event.update_id})
                if claimed.first() is None:
                    return None
            after_commit: list[Callable[[], None]] = []
            data["db_session"] = session
            data["after_commit"] = after_commit
            if sync := data.get("notion_sync"):
                data["notion_sync"] = NotionSyncAfterCommit(sync, after_commit)
            data["user_repo"] = UserRepo(session)
            data["token_repo"] = TokenRepo(session)
            data["config_repo"] = ConfigRepo(session)
            data["day_plan_repo"] = DayPlanRepo(session)
            data["habit_repo"] = HabitRepo(session)
            data["setup_session_repo"] = SetupSessionRepo(session)
            data["task_repo"] = TaskRepo(session)
            data["profile_repo"] = ProfileRepo(session)
            data["plan_draft_repo"] = PlanDraftRepo(session)
            data["project_repo"] = ProjectRepo(session)
            data["project_mapping_repo"] = ProjectMappingRepo(session)
            data["inbox_repo"] = InboxRepo(session)
            data["note_repo"] = NoteRepo(session)
            data["reminder_repo"] = ReminderRepo(session)
            data["note_notion_config_repo"] = NoteNotionConfigRepo(session)
            try:
                result = await handler(event, data)
                await session.commit()
                for callback in after_commit:
                    callback()
                return result
            except Exception:
                await session.rollback()
                raise
