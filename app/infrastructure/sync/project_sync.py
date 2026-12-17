from __future__ import annotations

import logging

from app.domain.entities.notion_config import NotionConfig
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.notion.project_catalog import ProjectCatalog
from app.infrastructure.notion.project_fetcher import ProjectPageFetcher

logger = logging.getLogger(__name__)


async def sync_projects(session, client, config: NotionConfig) -> None:
    projects = ProjectRepo(session)
    mappings = ProjectMappingRepo(session)
    field = config.get_mapping(FieldRole.PROJECT)
    if field is None or field.field_type != NotionFieldType.RELATION:
        return

    # Serialize reconciliation with local catalog writes and other sync workers.
    await projects.lock_catalog(config.user_id)
    target = await ProjectCatalog.resolve(client, config)
    if target is None:
        return
    pages = await ProjectPageFetcher().fetch_pages(
        client, target.database_id, target.data_source_id
    )
    local = await projects.list_all(config.user_id)
    by_name = {}
    for project in local:
        by_name.setdefault(project.name.casefold(), project)
    links = {
        link.project_id: link.notion_project_page_id
        for link in await mappings.list_for_config(config.id)
    }
    known_pages = set(links.values()) | await mappings.removed_page_ids(config.id)
    linked_projects = set()

    for page in sorted(pages, key=lambda item: item.id):
        if page.id in known_pages:
            continue
        project = by_name.get(page.title.casefold())
        if project and project.id in links and links[project.id] is None:
            # A manual choice to leave a project unlinked takes precedence.
            continue
        if project is None or project.id in links:
            name = page.title
            suffix = 2
            while name.casefold() in by_name:
                name = f"{page.title} ({suffix})"
                suffix += 1
            project = await projects.create(config.user_id, name)
            by_name[name.casefold()] = project
        else:
            linked_projects.add(project.id)
        await mappings.upsert(project.id, config.id, page.id)
        links[project.id] = page.id

    for project in local:
        if project.is_archived or project.id in links:
            continue
        try:
            page_id = await target.create_page(client, project.name)
        except Exception:
            logger.exception("Failed to create Notion project %s; will retry", project.id)
            continue
        await mappings.upsert(project.id, config.id, page_id)
        linked_projects.add(project.id)

    await TaskRepo(session).mark_projects_dirty(config.user_id, linked_projects)


async def task_project_page(mappings, config: NotionConfig, project_id: int | None) -> str | None:
    field = config.get_mapping(FieldRole.PROJECT)
    if project_id is None or field is None or field.field_type != NotionFieldType.RELATION:
        return None
    link = await mappings.get(project_id, config.id) if mappings is not None else None
    if link is not None:
        return link.notion_project_page_id  # Includes an explicit manual opt-out.
    raise ValueError(f"Project {project_id} is waiting for its Notion page")
