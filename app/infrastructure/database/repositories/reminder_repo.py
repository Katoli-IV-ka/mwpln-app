from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.reminder import Reminder, ReminderStatus
from app.infrastructure.database.models import Reminder as ReminderORM


class ReminderRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, user_id: int, content: str, scheduled_at: datetime) -> Reminder:
        orm = ReminderORM(
            user_id=user_id,
            content=content,
            scheduled_at=scheduled_at,
            next_attempt_at=scheduled_at,
            status=ReminderStatus.SCHEDULED.value,
            attempt_count=0,
        )
        self._session.add(orm)
        await self._session.flush()
        return self._to_domain(orm)

    async def claim_due(self, now: datetime) -> list[Reminder]:
        stmt = (
            select(ReminderORM)
            .where(
                ReminderORM.status.in_(
                    (ReminderStatus.SCHEDULED.value, ReminderStatus.DELIVERING.value)
                ),
                ReminderORM.next_attempt_at <= now,
            )
            .order_by(ReminderORM.next_attempt_at, ReminderORM.id)
            .with_for_update(skip_locked=True)
        )
        reminders = list((await self._session.execute(stmt)).scalars().all())
        for reminder in reminders:
            reminder.status = ReminderStatus.DELIVERING.value
            reminder.next_attempt_at = now + timedelta(minutes=5)
        if reminders:
            await self._session.flush()
        return [self._to_domain(item) for item in reminders]

    async def mark_delivered(self, reminder_id: int) -> None:
        orm = await self._session.get(ReminderORM, reminder_id)
        if orm is None:
            return
        orm.status = ReminderStatus.DELIVERED.value
        await self._session.flush()

    async def schedule_retry(self, reminder_id: int, next_attempt_at: datetime) -> None:
        orm = await self._session.get(ReminderORM, reminder_id)
        if orm is None:
            return
        orm.status = ReminderStatus.SCHEDULED.value
        orm.next_attempt_at = next_attempt_at
        orm.attempt_count += 1
        await self._session.flush()

    async def mark_failed(self, reminder_id: int) -> None:
        orm = await self._session.get(ReminderORM, reminder_id)
        if orm is None:
            return
        orm.status = ReminderStatus.FAILED.value
        await self._session.flush()

    @staticmethod
    def _to_domain(orm: ReminderORM) -> Reminder:
        return Reminder(
            id=orm.id,
            user_id=orm.user_id,
            content=orm.content,
            scheduled_at=orm.scheduled_at,
            status=ReminderStatus(orm.status),
            next_attempt_at=orm.next_attempt_at,
            attempt_count=orm.attempt_count,
        )
