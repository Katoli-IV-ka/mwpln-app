from __future__ import annotations

import asyncio
import logging

from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.sync.notion_sync import NotionSync

logger = logging.getLogger(__name__)


class SyncScheduler:
    """Периодический опрос Notion — обязательный механизм синхронизации.

    Он же подметает локальные изменения, не доехавшие до Notion, поэтому
    работоспособность не зависит от вебхуков.
    """

    def __init__(
        self,
        notion_sync: NotionSync,
        session_factory,
        interval_seconds: int = 180,
    ) -> None:
        self._sync = notion_sync
        self._session_factory = session_factory
        self._interval = interval_seconds
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop())
        logger.info("Sync scheduler started, interval=%ds", self._interval)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("Sync scheduler stopped")

    async def run_once(self) -> None:
        user_ids = await self._active_user_ids()
        for user_id in user_ids:
            try:
                await self._sync.sync_user(user_id)
            except Exception:
                logger.exception("Periodic sync failed for user %d", user_id)

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval)
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Sync loop iteration failed")

    async def _active_user_ids(self) -> list[int]:
        async with self._session_factory() as session:
            configs = await ConfigRepo(session).list_all_active()
        return [config.user_id for config in configs]
