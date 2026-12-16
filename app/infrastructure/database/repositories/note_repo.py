from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.entities.inbox import InboxItem
from app.domain.entities.note import Note, NoteAttachment
from app.infrastructure.database.models import InboxAttachment, Note as NoteORM


class NoteRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_from_item(
        self, item: InboxItem, title: str, content: str | None
    ) -> Note:
        note = NoteORM(user_id=item.user_id, title=title, content=content)
        self._session.add(note)
        await self._session.flush()
        stmt = select(InboxAttachment).where(InboxAttachment.item_id == item.id)
        attachments = list((await self._session.execute(stmt)).scalars().all())
        for attachment in attachments:
            attachment.note_id = note.id
        await self._session.flush()
        return self._to_domain(note)

    async def mark_dirty(self, user_id: int, note_id: int) -> bool:
        note = await self._get(user_id, note_id)
        if note is None:
            return False
        note.notion_dirty = True
        await self._session.flush()
        return True

    async def list_dirty_for_user(self, user_id: int) -> list[Note]:
        stmt = (
            select(NoteORM)
            .where(NoteORM.user_id == user_id, NoteORM.notion_dirty.is_(True))
            .order_by(NoteORM.id)
        )
        return [self._to_domain(note) for note in (await self._session.execute(stmt)).scalars()]

    async def set_notion_page_id(self, user_id: int, note_id: int, page_id: str) -> bool:
        note = await self._get(user_id, note_id)
        if note is None:
            return False
        note.notion_page_id = page_id
        await self._session.flush()
        return True

    async def list_unattached_images(self, user_id: int, note_id: int) -> list[NoteAttachment]:
        note = await self._get(user_id, note_id, with_attachments=True)
        if note is None:
            return []
        return [
            NoteAttachment(
                id=attachment.id,
                note_id=note_id,
                filename=attachment.filename,
                mime_type=attachment.mime_type,
                content_bytes=attachment.content_bytes,
                notion_block_id=attachment.notion_block_id,
            )
            for attachment in note.attachments
            if attachment.notion_block_id is None
        ]

    async def mark_image_attached(
        self, user_id: int, attachment_id: int, block_id: str
    ) -> bool:
        stmt = (
            select(InboxAttachment)
            .join(NoteORM, InboxAttachment.note_id == NoteORM.id)
            .where(InboxAttachment.id == attachment_id, NoteORM.user_id == user_id)
        )
        attachment = (await self._session.execute(stmt)).scalar_one_or_none()
        if attachment is None:
            return False
        attachment.notion_block_id = block_id
        await self._session.flush()
        return True

    async def mark_synced(self, user_id: int, note_id: int) -> bool:
        note = await self._get(user_id, note_id, with_attachments=True)
        if note is None or not note.notion_page_id:
            return False
        if any(attachment.notion_block_id is None for attachment in note.attachments):
            return False
        note.notion_dirty = False
        note.notion_last_synced_at = datetime.now(timezone.utc)
        await self._session.flush()
        return True

    async def _get(
        self, user_id: int, note_id: int, *, with_attachments: bool = False
    ) -> NoteORM | None:
        stmt = select(NoteORM).where(NoteORM.user_id == user_id, NoteORM.id == note_id)
        if with_attachments:
            stmt = stmt.options(selectinload(NoteORM.attachments))
        return (await self._session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    def _to_domain(orm: NoteORM) -> Note:
        return Note(
            id=orm.id,
            user_id=orm.user_id,
            title=orm.title,
            content=orm.content,
            created_at=orm.created_at,
            notion_page_id=orm.notion_page_id,
            notion_dirty=orm.notion_dirty,
            notion_last_synced_at=orm.notion_last_synced_at,
        )
