from __future__ import annotations

import asyncio
from collections import defaultdict

from sqlalchemy import text
import logging

from notion_client import AsyncClient

from app.domain.entities.notion_config import NotionConfig
from app.domain.entities.manual_sync import SyncMode, SyncPreview
from app.domain.entities.task import Task
from app.domain.value_objects.field_role import FieldRole
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.task_creator import TaskCreator
from app.infrastructure.notion.task_fetcher import TaskFetcher
from app.infrastructure.notion.task_updater import TaskUpdater
from app.infrastructure.notion.project_updater import ProjectUpdater
from app.infrastructure.sync.project_sync import sync_projects, task_project_page

logger = logging.getLogger(__name__)


class SyncPreviewChanged(ValueError):
    pass


class NotionSync:
    """Двусторонняя синхронизация локальных задач с Notion.

    Push самовосстанавливающийся: мутация помечает задачу `notion_dirty`,
    успешная отправка снимает флаг. Всё, что не доехало (перезапуск, сбой
    Notion), подметается периодическим опросом.
    """

    def __init__(
        self,
        session_factory,
        encryption: TokenEncryption,
        notion_factory: NotionClientFactory,
        task_fetcher: TaskFetcher,
        task_creator: TaskCreator,
        task_updater: TaskUpdater,
        project_updater: ProjectUpdater | None = None,
        enabled: bool = True,
    ) -> None:
        self._session_factory = session_factory
        self._encryption = encryption
        self._notion_factory = notion_factory
        self._task_fetcher = task_fetcher
        self._task_creator = task_creator
        self._task_updater = task_updater
        self._project_updater = project_updater
        self._enabled = enabled
        self._locks = defaultdict(asyncio.Lock)
        self._scheduled: dict[int, asyncio.Task] = {}
        self._reschedule: set[int] = set()

    # ─── Публичный интерфейс ──────────────────────────────────────────────

    def schedule_sync(self, user_id: int) -> None:
        """Немедленная фоновая синхронизация. Ответ пользователю её не ждёт."""
        if not self._enabled:
            return
        pending = self._scheduled.get(user_id)
        if pending is None or pending.done():
            self._scheduled[user_id] = asyncio.create_task(self._safe_sync_user(user_id))
        else:
            self._reschedule.add(user_id)

    def schedule_archive(self, user_id: int, notion_page_id: str) -> None:
        # The deletion transaction adds the archive request to the queue.
        self.schedule_sync(user_id)

    def user_lock(self, user_id: int) -> asyncio.Lock:
        return self._locks[user_id]

    async def sync_user(self, user_id: int) -> None:
        """Run one pull/push cycle for this user at a time."""
        if not self._enabled:
            return
        async with self.user_lock(user_id):
            await self._sync_user(user_id)

    async def _sync_user(self, user_id: int) -> None:
        async with self._session_factory() as session:
            context = await self._load_context(session, user_id)
            if context is None:
                return
            config, token = context

        client = self._notion_factory.create(token)
        try:
            await self._sync_projects(client, config)
            await self._archive_pending(client, config, user_id)
            await self._pull(client, config, user_id)
            await self._push_pending(client, config, user_id)
        finally:
            await client.aclose()

    async def preview_manual_sync(self, user_id: int, mode: SyncMode) -> SyncPreview:
        """Считает последствия ручного запуска, не меняя локальные или удалённые данные."""
        if not self._enabled:
            raise RuntimeError("Синхронизация отключена.")
        async with self._session_factory() as session:
            context = await self._load_context(session, user_id)
            if context is None:
                raise RuntimeError("Notion не подключён.")
            config, token = context
            tasks = await TaskRepo(session).list_syncable(user_id)

        client = self._notion_factory.create(token)
        try:
            remote_tasks = await self._task_fetcher.fetch_tasks(client, config)
        finally:
            await client.aclose()
        return self._build_preview(mode, tasks, remote_tasks)

    async def run_manual_sync(
        self, user_id: int, mode: SyncMode, *, expected: SyncPreview | None = None
    ) -> SyncPreview:
        """Выполняет подтверждённую ручную синхронизацию задач."""
        async with self.user_lock(user_id):
            return await self._run_manual_sync(user_id, mode, expected)

    async def _run_manual_sync(self, user_id, mode, expected):
        preview = await self.preview_manual_sync(user_id, mode)
        if expected is not None and preview != expected:
            raise SyncPreviewChanged()
        if mode is SyncMode.NORMAL:
            await self._sync_user(user_id)
            return preview

        async with self._session_factory() as session:
            context = await self._load_context(session, user_id)
            if context is None:
                raise RuntimeError("Notion не подключён.")
            config, token = context
            local_tasks = await TaskRepo(session).list_syncable(user_id)

        client = self._notion_factory.create(token)
        try:
            await self._sync_projects(client, config)
            remote_tasks = await self._task_fetcher.fetch_tasks(client, config)
            if mode is SyncMode.NOTION:
                await self._replace_local_from_notion(
                    user_id, config, remote_tasks, local_tasks
                )
            else:
                async with self._session_factory() as session:
                    await self._replace_notion_from_local(
                        client, config, user_id, remote_tasks, local_tasks,
                        TaskRepo(session), ProjectMappingRepo(session),
                    )
                    await session.commit()
        finally:
            await client.aclose()
        return preview

    @staticmethod
    def _build_preview(mode: SyncMode, local_tasks: list[Task], remote_tasks) -> SyncPreview:
        local_by_page = {
            task.notion_page_id: task for task in local_tasks if task.notion_page_id
        }
        remote_by_page = {task.id: task for task in remote_tasks}
        local_only = [
            task for task in local_tasks
            if task.notion_page_id is None or task.notion_page_id not in remote_by_page
        ]
        remote_only = [task for task in remote_tasks if task.id not in local_by_page]
        shared_updates = sum(
            NotionSync._tasks_differ(local_by_page[page_id], remote)
            for page_id, remote in remote_by_page.items() if page_id in local_by_page
        )
        if mode is SyncMode.NOTION:
            return SyncPreview(mode, create_count=len(remote_only), update_count=shared_updates,
                               archive_count=len(local_only))
        if mode is SyncMode.TELEGRAM:
            return SyncPreview(mode, create_count=sum(task.notion_page_id is None for task in local_tasks),
                               update_count=shared_updates, archive_count=len(remote_only))
        return SyncPreview(mode, create_count=len(remote_only) + sum(
            task.notion_page_id is None for task in local_tasks
        ), update_count=shared_updates)

    @staticmethod
    def _tasks_differ(local: Task, remote) -> bool:
        remote_due_date = remote.date.date() if remote.date else None
        return any((
            local.title != remote.title,
            local.is_completed != remote.is_completed,
            local.due_date != remote_due_date,
            (local.description or None) != (remote.description or None),
        ))

    async def _replace_local_from_notion(
        self, user_id: int, config: NotionConfig, remote_tasks, local_tasks: list[Task]
    ) -> None:
        remote_ids = {remote.id for remote in remote_tasks}
        async with self._session_factory() as session:
            task_repo = TaskRepo(session)
            mapping_repo = ProjectMappingRepo(session)
            for remote in remote_tasks:
                await self._apply_remote_task(
                    task_repo, user_id, remote, mapping_repo, config.id,
                    include_archived=True,
                    project_field=config.get_mapping(FieldRole.PROJECT) is not None,
                )
            for task in local_tasks:
                if task.id is not None and task.notion_page_id not in remote_ids:
                    await task_repo.archive(user_id, task.id)
            await ConfigRepo(session).touch_last_synced(config.id)
            await session.commit()

    async def _replace_notion_from_local(
        self, client: AsyncClient, config: NotionConfig, user_id: int,
        remote_tasks, local_tasks: list[Task], task_repo: TaskRepo,
        mapping_repo: ProjectMappingRepo,
    ) -> None:
        remote_ids = {remote.id for remote in remote_tasks}
        local_page_ids = {task.notion_page_id for task in local_tasks if task.notion_page_id}
        for task in local_tasks:
            await self.push_task(client, config, task, task_repo, mapping_repo)
        for remote_id in remote_ids - local_page_ids:
            await self._task_updater.archive(client, remote_id, config)

    # ─── Push ─────────────────────────────────────────────────────────────

    async def push_task(
        self,
        client: AsyncClient,
        config: NotionConfig,
        task: Task,
        task_repo: TaskRepo,
        mapping_repo: ProjectMappingRepo | None = None,
    ) -> str | None:
        """Отправляет одну задачу. Флаг снимается только при успехе —
        исключение оставляет задачу помеченной для следующей попытки."""
        if task.id is None:
            return None

        project_page_id = None
        if task.notion_project_dirty or not task.notion_page_id:
            project_page_id = await task_project_page(mapping_repo, config, task.project_id)
        page_id = task.notion_page_id
        if not page_id:
            page_id = await self._task_creator.create(
                client,
                config,
                title=task.title,
                project_page_id=project_page_id,
                due_date=task.due_date,
                is_completed=task.is_completed,
                description=task.description,
            )
        else:
            await self._task_updater.update_title(client, page_id, task.title, config)
            if config.get_mapping(FieldRole.DESCRIPTION):
                await self._task_updater.update_description(
                    client, page_id, task.description, config
                )
            await self._task_updater.update_due_date(
                client, page_id, task.due_date, config
            )
            if task.is_completed:
                await self._task_updater.mark_done(client, page_id, config)
            else:
                await self._task_updater.mark_not_done(client, page_id, config)
            if task.notion_project_dirty:
                await self._task_updater.update_project_relation(
                    client, page_id, config, project_page_id
                )

        synced_kwargs = {
            "user_id": task.user_id,
            "task_id": task.id,
            "notion_page_id": page_id,
        }
        if task.notion_project_dirty:
            synced_kwargs["project_synced"] = True
        await task_repo.mark_synced(**synced_kwargs)
        return page_id

    async def _push_pending(
        self, client: AsyncClient, config: NotionConfig, user_id: int
    ) -> None:
        async with self._session_factory() as session:
            pending = await TaskRepo(session).list_dirty(user_id)
        for candidate in pending:
            try:
                async with self._session_factory.begin() as session:
                    task_repo = TaskRepo(session)
                    task = await task_repo.get(user_id, candidate.id, lock=True)
                    if task and task.notion_dirty:
                        await self.push_task(client, config, task, task_repo, ProjectMappingRepo(session))
            except Exception:
                logger.exception("Failed to push task %s to Notion, will retry later", candidate.id)
        async with self._session_factory() as session:
            mapping_repo = ProjectMappingRepo(session)
            if self._project_updater is not None:
                project_repo = ProjectRepo(session)
                for mapping in await mapping_repo.list_dirty_names(config.id):
                    projects = await project_repo.get_many(user_id, {mapping.project_id})
                    if not projects or mapping.notion_project_page_id is None:
                        continue
                    try:
                        await self._project_updater.update_title(
                            client, mapping.notion_project_page_id, projects[0].name
                        )
                        await mapping_repo.mark_name_synced(
                            mapping.project_id, config.id
                        )
                    except Exception:
                        logger.exception(
                            "Failed to rename Notion project page %s",
                            mapping.notion_project_page_id,
                        )
            await session.commit()

    # ─── Pull ─────────────────────────────────────────────────────────────

    async def _pull(
        self, client: AsyncClient, config: NotionConfig, user_id: int
    ) -> None:
        remote_tasks = await self._task_fetcher.fetch_tasks(client, config)

        async with self._session_factory() as session:
            task_repo = TaskRepo(session)
            mapping_repo = ProjectMappingRepo(session)
            for remote in remote_tasks:
                pending_archive = await session.execute(text("""
                    SELECT 1 FROM assistant.notion_archives
                    WHERE user_id = :user AND config_id = :config AND page_id = :page
                """), {"user": user_id, "config": config.id, "page": remote.id})
                if pending_archive.first() is None:
                    await self._apply_remote_task(
                        task_repo, user_id, remote, mapping_repo, config.id,
                        project_field=config.get_mapping(FieldRole.PROJECT) is not None,
                    )
            await ConfigRepo(session).touch_last_synced(config.id)
            await session.commit()

    async def _apply_remote_task(
        self,
        task_repo: TaskRepo,
        user_id: int,
        remote,
        mapping_repo: ProjectMappingRepo | None = None,
        config_id: int | None = None,
        include_archived: bool = False,
        project_field: bool = True,
    ) -> None:
        local = await task_repo.get_by_notion_page_id(
            user_id, remote.id, include_archived=include_archived
        )
        project_id = None
        if mapping_repo is not None and config_id is not None:
            for page_id in remote.project_page_ids:
                project_id = await mapping_repo.find_project_id(
                    config_id=config_id, page_id=page_id
                )
                if project_id is not None:
                    break
        project_name = None
        project_emoji = None
        if mapping_repo is None:
            project_name = remote.project_names[0] if remote.project_names else remote.project_name
            project_emoji = remote.project_emojis.get(project_name) if project_name else None
        due_date = remote.date.date() if remote.date else None

        if local is None:
            created = await task_repo.create(
                Task(
                    user_id=user_id,
                    title=remote.title,
                    is_completed=remote.is_completed,
                    project_id=project_id,
                    project_name=project_name,
                    project_emoji=project_emoji,
                    due_date=due_date,
                    description=remote.description,
                    notion_page_id=remote.id,
                )
            )
            # Задача пришла из Notion — отправлять её обратно не нужно.
            if created.id is not None:
                await task_repo.mark_synced(
                    user_id=user_id, task_id=created.id, notion_page_id=remote.id
                )
            return

        # Неотправленная локальная правка побеждает только если она новее.
        # Старые записи без remote timestamp сохраняют прежнюю безопасную логику.
        if local.notion_dirty and not self._remote_is_newer(local, remote):
            return

        if local.id is not None:
            if project_id is None and local.project_id is not None and (
                local.notion_project_dirty or remote.project_page_ids
                or not project_field
            ):
                project_id = local.project_id
            await task_repo.apply_remote(
                user_id=user_id,
                task_id=local.id,
                title=remote.title,
                is_completed=remote.is_completed,
                project_name=project_name,
                project_emoji=project_emoji,
                due_date=due_date,
                description=remote.description,
                project_id=project_id,
            )

    @staticmethod
    def _remote_is_newer(local: Task, remote) -> bool:
        return bool(
            local.updated_at
            and remote.updated_time
            and remote.updated_time > local.updated_at
        )

    # ─── Вспомогательное ──────────────────────────────────────────────────

    async def _load_context(
        self, session, user_id: int
    ) -> tuple[NotionConfig, str] | None:
        config = await ConfigRepo(session).get_active_config(user_id)
        if config is None:
            return None
        encrypted = await TokenRepo(session).get_token(user_id)
        if not encrypted:
            return None
        return config, self._encryption.decrypt(encrypted)

    async def _sync_projects(self, client: AsyncClient, config: NotionConfig) -> None:
        try:
            async with self._session_factory.begin() as session:
                await sync_projects(session, client, config)
        except Exception:
            logger.exception("Failed to sync projects for user %d; will retry", config.user_id)

    async def _safe_sync_user(self, user_id: int) -> None:
        while True:
            self._reschedule.discard(user_id)
            try:
                await self.sync_user(user_id)
            except Exception:
                logger.exception("Background sync failed for user %d", user_id)
            if user_id not in self._reschedule:
                return

    async def _archive_pending(self, client, config, user_id: int) -> None:
        async with self._session_factory() as session:
            request = await session.execute(text("""
                SELECT page_id FROM assistant.notion_archives
                WHERE user_id = :user AND config_id = :config AND archived_at IS NULL
            """), {"user": user_id, "config": config.id})
            pages = request.scalars().all()
        for page in pages:
            try:
                await self._task_updater.archive(client, page, config)
                async with self._session_factory.begin() as session:
                    await session.execute(text("""
                        UPDATE assistant.notion_archives SET archived_at = now()
                        WHERE user_id = :user AND config_id = :config AND page_id = :page
                    """), {"user": user_id, "config": config.id, "page": page})
            except Exception:
                logger.exception("Could not archive Notion page %s; will retry", page)

    async def stop(self) -> None:
        jobs = list(self._scheduled.values())
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
