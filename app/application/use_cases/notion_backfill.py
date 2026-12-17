from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.notion_import import NotionImportBatch
from app.domain.exceptions import SetupIncompleteError, TokenNotFoundError
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.notion_import_repo import NotionImportRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.task_creator import TaskCreator
from app.infrastructure.sync.project_sync import sync_projects, task_project_page

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BackfillResult:
    batch_id: int
    imported_count: int
    failed_count: int
    complete: bool


class NotionBackfillUseCase:
    """Import a durable snapshot of tasks with their Notion project mappings."""

    def __init__(
        self,
        session: AsyncSession,
        import_repo: NotionImportRepo,
        task_repo: TaskRepo,
        config_repo: ConfigRepo,
        token_repo: TokenRepo,
        encryption: TokenEncryption,
        notion_factory: NotionClientFactory,
        task_creator: TaskCreator,
        project_mapping_repo: ProjectMappingRepo | None = None,
    ) -> None:
        self._session = session
        self._import_repo = import_repo
        self._task_repo = task_repo
        self._config_repo = config_repo
        self._token_repo = token_repo
        self._encryption = encryption
        self._notion_factory = notion_factory
        self._task_creator = task_creator
        self._project_mapping_repo = project_mapping_repo

    async def accept(self, user_id: int, batch_id: int) -> BackfillResult:
        batch = await self._require_batch(user_id, batch_id, {
            "awaiting_decision", "partial", "running"
        })
        if batch.status == "awaiting_decision":
            await self._prepare_snapshot(batch)

        config = await self._config_repo.get_by_id(user_id, batch.config_id)
        if config is None:
            raise SetupIncompleteError()
        encrypted_token = await self._token_repo.get_token(user_id)
        if not encrypted_token:
            raise TokenNotFoundError()

        tasks = {
            task.id: task
            for task in await self._task_repo.list_by_ids(
                user_id, await self._import_repo.all_task_ids(batch.id)
            )
            if task.id is not None
        }
        client = self._notion_factory.create(self._encryption.decrypt(encrypted_token))
        imported_count = 0
        failed_count = 0
        try:
            try:
                await sync_projects(self._session, client, config)
                await self._session.commit()
            except Exception:
                await self._session.rollback()
                logger.exception("Notion project sync failed during backfill for user %d", user_id)
            for item in await self._import_repo.pending_items(batch.id):
                task = tasks.get(item.task_id)
                if task is None:
                    await self._import_repo.mark_item_failed(item.id, "Local task is missing")
                    await self._session.commit()
                    failed_count += 1
                    continue
                try:
                    project_page_id = await task_project_page(
                        self._project_mapping_repo, config, task.project_id
                    )
                    page_id = await self._task_creator.create(
                        client,
                        config,
                        title=task.title,
                        project_page_id=project_page_id,
                        due_date=task.due_date,
                        is_completed=task.is_completed,
                        description=task.description,
                    )
                    await self._task_repo.mark_synced(
                        user_id=user_id, task_id=task.id, notion_page_id=page_id, project_synced=True
                    )
                    await self._import_repo.mark_item_succeeded(item.id, page_id)
                    await self._session.commit()
                    imported_count += 1
                except Exception:
                    logger.exception("Notion backfill failed for task %d", item.task_id)
                    await self._session.rollback()
                    await self._import_repo.mark_item_failed(item.id, "Notion request failed")
                    await self._session.commit()
                    failed_count += 1
        finally:
            await client.aclose()

        complete = failed_count == 0 and not await self._import_repo.pending_items(batch.id)
        await self._import_repo.set_status(batch.id, "completed" if complete else "partial")
        await self._session.commit()
        return BackfillResult(batch.id, imported_count, failed_count, complete)

    async def retry(self, user_id: int, batch_id: int) -> BackfillResult:
        return await self.accept(user_id, batch_id)

    async def reject(self, user_id: int, batch_id: int) -> None:
        batch = await self._require_batch(user_id, batch_id, {"awaiting_decision"})
        task_ids = await self._import_repo.all_task_ids(batch.id)
        await self._task_repo.detach_notion_pages(user_id, task_ids)
        await self._import_repo.skip_pending_items(batch.id)
        await self._import_repo.set_status(batch.id, "rejected")
        await self._config_repo.set_sync_ready(batch.config_id, True)
        await self._session.commit()

    async def _prepare_snapshot(self, batch: NotionImportBatch) -> None:
        await self._task_repo.detach_notion_pages(
            batch.user_id, await self._import_repo.all_task_ids(batch.id)
        )
        await self._import_repo.set_status(batch.id, "running")
        await self._config_repo.set_sync_ready(batch.config_id, True)
        await self._session.commit()

    async def _require_batch(
        self, user_id: int, batch_id: int, allowed_statuses: set[str]
    ) -> NotionImportBatch:
        batch = await self._import_repo.get(user_id, batch_id)
        if batch is None or batch.status not in allowed_statuses:
            raise SetupIncompleteError()
        return batch
