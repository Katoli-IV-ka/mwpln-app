from __future__ import annotations

import asyncio
import logging

from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.sync.note_notion_sync import NoteNotionSync

logger = logging.getLogger(__name__)


class NoteSyncScheduler:
    def __init__(
        self, note_sync: NoteNotionSync, session_factory, interval_seconds: int = 180
    ) -> None:
        self._sync = note_sync
        self._session_factory = session_factory
        self._interval = interval_seconds
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def run_once(self) -> None:
        for user_id in await self._active_user_ids():
            try:
                await self._sync.sync_user(user_id)
            except Exception as exc:
                logger.warning("Periodic note sync failed user_id=%d error=%s", user_id, type(exc).__name__)

    async def _active_user_ids(self) -> list[int]:
        async with self._session_factory() as session:
            configs = await NoteNotionConfigRepo(session).list_active()
        return [config.user_id for config in configs]

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval)
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Periodic note sync iteration failed error=%s", type(exc).__name__)
