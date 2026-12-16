from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.notion_import import NotionImportBatch, NotionImportItem
from app.infrastructure.database.models import (
    NotionImportBatch as NotionImportBatchORM,
    NotionImportItem as NotionImportItemORM,
)


class NotionImportRepo:
    def __init__(self, session: AsyncSession):
        self._session = session

    async def create_batch(
        self, user_id: int, config_id: int, mode: str, task_ids: list[int]
    ) -> NotionImportBatch:
        batch = NotionImportBatchORM(
            user_id=user_id,
            config_id=config_id,
            mode=mode,
            status="awaiting_decision",
        )
        self._session.add(batch)
        await self._session.flush()
        for task_id in sorted({task_id for task_id in task_ids if task_id > 0}):
            self._session.add(
                NotionImportItemORM(batch_id=batch.id, task_id=task_id, status="pending")
            )
        await self._session.flush()
        return self._batch_to_domain(batch)

    async def get(self, user_id: int, batch_id: int) -> NotionImportBatch | None:
        result = await self._session.execute(
            select(NotionImportBatchORM).where(
                NotionImportBatchORM.user_id == user_id,
                NotionImportBatchORM.id == batch_id,
            )
        )
        batch = result.scalar_one_or_none()
        return self._batch_to_domain(batch) if batch is not None else None

    async def all_task_ids(self, batch_id: int) -> list[int]:
        result = await self._session.execute(
            select(NotionImportItemORM.task_id)
            .where(NotionImportItemORM.batch_id == batch_id)
            .order_by(NotionImportItemORM.id)
        )
        return list(result.scalars().all())

    async def pending_items(self, batch_id: int) -> list[NotionImportItem]:
        result = await self._session.execute(
            select(NotionImportItemORM)
            .where(
                NotionImportItemORM.batch_id == batch_id,
                NotionImportItemORM.status.in_(("pending", "failed")),
            )
            .order_by(NotionImportItemORM.id)
        )
        return [self._item_to_domain(item) for item in result.scalars().all()]

    async def mark_item_succeeded(self, item_id: int, page_id: str) -> None:
        await self._session.execute(
            update(NotionImportItemORM)
            .where(NotionImportItemORM.id == item_id)
            .values(status="succeeded", notion_page_id=page_id, error=None)
        )

    async def mark_item_failed(self, item_id: int, error: str) -> None:
        await self._session.execute(
            update(NotionImportItemORM)
            .where(NotionImportItemORM.id == item_id)
            .values(status="failed", error=error[:500])
        )

    async def skip_pending_items(self, batch_id: int) -> None:
        await self._session.execute(
            update(NotionImportItemORM)
            .where(
                NotionImportItemORM.batch_id == batch_id,
                NotionImportItemORM.status.in_(("pending", "failed")),
            )
            .values(status="skipped")
        )

    async def set_status(self, batch_id: int, status: str) -> None:
        await self._session.execute(
            update(NotionImportBatchORM)
            .where(NotionImportBatchORM.id == batch_id)
            .values(status=status)
        )

    @staticmethod
    def _batch_to_domain(batch: NotionImportBatchORM) -> NotionImportBatch:
        return NotionImportBatch(
            id=batch.id,
            user_id=batch.user_id,
            config_id=batch.config_id,
            mode=batch.mode,
            status=batch.status,
        )

    @staticmethod
    def _item_to_domain(item: NotionImportItemORM) -> NotionImportItem:
        return NotionImportItem(
            id=item.id,
            batch_id=item.batch_id,
            task_id=item.task_id,
            status=item.status,
            notion_page_id=item.notion_page_id,
        )
