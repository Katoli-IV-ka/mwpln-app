from __future__ import annotations

from dataclasses import dataclass

from notion_client import AsyncClient

from app.domain.entities.project_mapping import ProjectMapping
from app.domain.exceptions import SetupIncompleteError
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.notion.project_catalog import ProjectCatalog
from app.infrastructure.notion.project_fetcher import NotionProjectPage, ProjectPageFetcher


@dataclass(frozen=True)
class ProjectMappingPreparation:
    projects: list
    pages: list[NotionProjectPage]


class ProjectMappingUseCase:
    def __init__(
        self,
        project_repo: ProjectRepo,
        mapping_repo: ProjectMappingRepo,
        task_repo: TaskRepo,
        config_repo: ConfigRepo,
        page_fetcher: ProjectPageFetcher,
    ) -> None:
        self._project_repo = project_repo
        self._mapping_repo = mapping_repo
        self._task_repo = task_repo
        self._config_repo = config_repo
        self._page_fetcher = page_fetcher

    async def prepare(
        self, user_id: int, config_id: int, client: AsyncClient
    ) -> ProjectMappingPreparation:
        config = await self._config_repo.get_by_id(user_id, config_id)
        target = await ProjectCatalog.resolve(client, config) if config else None
        if target is None:
            raise SetupIncompleteError()
        pages = await self._page_fetcher.fetch_pages(
            client, target.database_id, target.data_source_id
        )
        return ProjectMappingPreparation(
            projects=await self._project_repo.list_active(user_id), pages=pages
        )

    async def save_choice(
        self,
        user_id: int,
        config_id: int,
        project_id: int,
        page_id: str | None,
        available_page_ids: set[str],
    ) -> ProjectMapping:
        if await self._config_repo.get_by_id(user_id, config_id) is None:
            raise SetupIncompleteError()
        if await self._project_repo.get_active(user_id, project_id) is None:
            raise SetupIncompleteError()
        if page_id is not None and page_id not in available_page_ids:
            raise SetupIncompleteError()
        return await self._mapping_repo.upsert(project_id, config_id, page_id)

    async def preview_apply(self, user_id: int, project_ids: set[int]) -> int:
        return await self._task_repo.count_with_projects(
            user_id, project_ids, only_synced=True
        )

    async def apply(self, user_id: int, project_ids: set[int]) -> int:
        return await self._task_repo.mark_projects_dirty(
            user_id, project_ids, only_synced=True
        )
