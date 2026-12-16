from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError

from app.infrastructure.database.repositories.inbox_repo import InboxRepo
from app.infrastructure.database.repositories.reminder_repo import ReminderRepo

logger = logging.getLogger(__name__)


class InboxScheduler:
    def __init__(
        self,
        bot: Bot,
        session_factory,
        interval_seconds: int = 30,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._bot = bot
        self._session_factory = session_factory
        self._interval = interval_seconds
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())
            logger.info("Inbox scheduler started, interval=%ds", self._interval)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("Inbox scheduler stopped")

    async def run_once(self) -> None:
        now = self._clock()
        async with self._session_factory() as session:
            inbox_repo = InboxRepo(session)
            reminder_repo = ReminderRepo(session)
            await inbox_repo.purge_expired_deletions(now)
            reminders = await reminder_repo.claim_due(now)
            await session.commit()

        for reminder in reminders:
            if reminder.id is None:
                continue
            async with self._session_factory() as session:
                reminder_repo = ReminderRepo(session)
                try:
                    await self._bot.send_message(reminder.user_id, f"⏲️ {reminder.content}")
                except TelegramForbiddenError:
                    await reminder_repo.mark_failed(reminder.id)
                    logger.warning("Reminder delivery forbidden for reminder_id=%d", reminder.id)
                except Exception:
                    await reminder_repo.schedule_retry(
                        reminder.id, now + timedelta(minutes=1)
                    )
                    logger.exception("Reminder delivery failed for reminder_id=%d", reminder.id)
                else:
                    await reminder_repo.mark_delivered(reminder.id)
                await session.commit()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._interval)
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Inbox scheduler iteration failed")
