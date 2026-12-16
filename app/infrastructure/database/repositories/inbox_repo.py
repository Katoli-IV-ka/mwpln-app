from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.entities.inbox import (
    InboxAttachment,
    InboxItem,
    InboxKind,
    InboxStatus,
)
from app.infrastructure.database.models import (
    InboxAttachment as InboxAttachmentORM,
)
from app.infrastructure.database.models import InboxItem as InboxItemORM


class InboxRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def capture_text(
        self, user_id: int, content: str, kind: InboxKind
    ) -> InboxItem:
        if kind not in {InboxKind.TEXT, InboxKind.VOICE_TRANSCRIPT}:
            raise ValueError("Text capture requires text or voice transcript kind")
        orm = InboxItemORM(
            user_id=user_id,
            kind=kind.value,
            content=content,
            status=InboxStatus.PENDING.value,
        )
        self._session.add(orm)
        await self._session.flush()
        # A newly created text item has no attachment collection loaded. Reading
        # ``orm.attachments`` here would trigger a lazy async query outside of
        # SQLAlchemy's greenlet bridge (MissingGreenlet in webhook handling).
        return self._to_domain(orm, attachment_rows=())

    async def capture_image(
        self,
        user_id: int,
        caption: str | None,
        filename: str,
        mime_type: str,
        data: bytes,
    ) -> InboxItem:
        orm = InboxItemORM(
            user_id=user_id,
            kind=InboxKind.IMAGE.value,
            content=caption,
            status=InboxStatus.PENDING.value,
        )
        self._session.add(orm)
        await self._session.flush()
        attachment = InboxAttachmentORM(
            item=orm,
            filename=filename,
            mime_type=mime_type,
            content_bytes=data,
        )
        self._session.add(attachment)
        await self._session.flush()
        return self._to_domain(orm, attachment_rows=(attachment,))

    async def get(self, user_id: int, item_id: int) -> InboxItem | None:
        orm = await self._get_orm(user_id, item_id)
        return self._to_domain(orm) if orm else None

    async def lock_actionable(self, user_id: int, item_id: int) -> InboxItem | None:
        stmt = (
            select(InboxItemORM)
            .options(selectinload(InboxItemORM.attachments))
            .where(
                InboxItemORM.id == item_id,
                InboxItemORM.user_id == user_id,
                InboxItemORM.status.in_((InboxStatus.PENDING.value, InboxStatus.DEFERRED.value)),
            )
            .with_for_update()
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def next_for_triage(self, user_id: int) -> InboxItem | None:
        rank = case((InboxItemORM.status == InboxStatus.PENDING.value, 0), else_=1)
        stmt = (
            select(InboxItemORM)
            .options(selectinload(InboxItemORM.attachments))
            .where(
                InboxItemORM.user_id == user_id,
                InboxItemORM.status.in_((InboxStatus.PENDING.value, InboxStatus.DEFERRED.value)),
            )
            .order_by(rank, InboxItemORM.created_at, InboxItemORM.id)
            .limit(1)
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def defer(self, user_id: int, item_id: int) -> InboxItem | None:
        orm = await self._get_actionable_orm(user_id, item_id)
        if orm is None:
            return None
        orm.status = InboxStatus.DEFERRED.value
        await self._session.flush()
        return self._to_domain(orm)

    async def begin_delete(
        self, user_id: int, item_id: int, now: datetime
    ) -> InboxItem | None:
        orm = await self._get_actionable_orm(user_id, item_id)
        if orm is None:
            return None
        orm.status = InboxStatus.DELETION_PENDING.value
        orm.delete_after = now + timedelta(seconds=30)
        await self._session.flush()
        return self._to_domain(orm)

    async def undo_delete(
        self, user_id: int, item_id: int, now: datetime
    ) -> InboxItem | None:
        orm = await self._get_orm(user_id, item_id)
        if (
            orm is None
            or orm.status != InboxStatus.DELETION_PENDING.value
            or orm.delete_after is None
            or orm.delete_after <= now
        ):
            return None
        orm.status = InboxStatus.PENDING.value
        orm.delete_after = None
        await self._session.flush()
        return self._to_domain(orm)

    async def mark_task(self, user_id: int, item_id: int, task_id: int) -> bool:
        return await self._mark_processed(
            user_id, item_id, InboxStatus.CONVERTED_TO_TASK, task_id=task_id
        )

    async def mark_note(self, user_id: int, item_id: int, note_id: int) -> bool:
        return await self._mark_processed(
            user_id, item_id, InboxStatus.SAVED_AS_NOTE, note_id=note_id
        )

    async def mark_reminder(self, user_id: int, item_id: int, reminder_id: int) -> bool:
        return await self._mark_processed(
            user_id, item_id, InboxStatus.REMINDER_CREATED, reminder_id=reminder_id
        )

    async def purge_expired_deletions(self, now: datetime) -> int:
        stmt = (
            select(InboxItemORM)
            .options(selectinload(InboxItemORM.attachments))
            .where(
                InboxItemORM.status == InboxStatus.DELETION_PENDING.value,
                InboxItemORM.delete_after <= now,
            )
            .with_for_update(skip_locked=True)
        )
        items = list((await self._session.execute(stmt)).scalars().all())
        for item in items:
            for attachment in tuple(item.attachments):
                if attachment.note_id is None:
                    await self._session.delete(attachment)
            item.content = None
            item.status = InboxStatus.DELETED.value
            item.delete_after = None
            item.processed_at = now
        if items:
            await self._session.flush()
        return len(items)

    async def _mark_processed(
        self,
        user_id: int,
        item_id: int,
        status: InboxStatus,
        *,
        task_id: int | None = None,
        note_id: int | None = None,
        reminder_id: int | None = None,
    ) -> bool:
        orm = await self._get_actionable_orm(user_id, item_id)
        if orm is None:
            return False
        orm.status = status.value
        orm.task_id = task_id
        orm.note_id = note_id
        orm.reminder_id = reminder_id
        orm.processed_at = datetime.now(timezone.utc)
        await self._session.flush()
        return True

    async def _get_actionable_orm(
        self, user_id: int, item_id: int
    ) -> InboxItemORM | None:
        orm = await self._get_orm(user_id, item_id)
        if orm is None or orm.status not in {
            InboxStatus.PENDING.value,
            InboxStatus.DEFERRED.value,
        }:
            return None
        return orm

    async def _get_orm(self, user_id: int, item_id: int) -> InboxItemORM | None:
        stmt = (
            select(InboxItemORM)
            .options(selectinload(InboxItemORM.attachments))
            .where(InboxItemORM.id == item_id, InboxItemORM.user_id == user_id)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    def _to_domain(
        orm: InboxItemORM,
        *,
        attachment_rows: tuple[InboxAttachmentORM, ...] | None = None,
    ) -> InboxItem:
        attachments = attachment_rows if attachment_rows is not None else tuple(orm.attachments)
        return InboxItem(
            id=orm.id,
            user_id=orm.user_id,
            kind=InboxKind(orm.kind),
            content=orm.content,
            status=InboxStatus(orm.status),
            created_at=orm.created_at,
            delete_after=orm.delete_after,
            task_id=orm.task_id,
            note_id=orm.note_id,
            reminder_id=orm.reminder_id,
            attachments=tuple(
                InboxAttachment(
                    id=item.id,
                    item_id=item.item_id,
                    filename=item.filename,
                    mime_type=item.mime_type,
                    content_bytes=item.content_bytes,
                    note_id=item.note_id,
                )
                for item in attachments
            ),
        )
