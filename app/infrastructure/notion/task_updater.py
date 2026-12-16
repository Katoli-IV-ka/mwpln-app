from __future__ import annotations

import logging
from datetime import date

from notion_client import AsyncClient

from app.domain.entities.field_mapping import FieldMapping
from app.domain.entities.notion_config import NotionConfig
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType
from app.infrastructure.notion.rich_text import build_rich_text_property

# ВНИМАНИЕ: с фазы 2 у этого модуля нет потребителей — задачи живут в локальной
# БД. Он не мёртвый код: это Notion-адаптер, который включается в фазе 3
# (двусторонняя синхронизация). Не удалять.

logger = logging.getLogger(__name__)


class TaskUpdater:
    async def mark_done(
        self, client: AsyncClient, page_id: str, config: NotionConfig
    ) -> bool:
        mapping = config.get_mapping(FieldRole.STATUS)
        if not mapping:
            logger.warning("No STATUS mapping found, skipping Notion update for %s", page_id)
            return False

        properties = self._build_done_properties(mapping)
        if not properties:
            logger.warning(
                "Could not build done properties for field_type=%s",
                mapping.field_type,
            )
            return False

        await client.pages.update(page_id=page_id, properties=properties)
        logger.info("Marked Notion page %s as done", page_id)
        return True

    async def mark_not_done(
        self, client: AsyncClient, page_id: str, config: NotionConfig
    ) -> bool:
        mapping = config.get_mapping(FieldRole.STATUS)
        if not mapping:
            logger.warning("No STATUS mapping found, skipping Notion update for %s", page_id)
            return False

        properties = self._build_not_done_properties(mapping)
        if not properties:
            logger.warning(
                "Could not build not-done properties for field_type=%s",
                mapping.field_type,
            )
            return False

        await client.pages.update(page_id=page_id, properties=properties)
        logger.info("Marked Notion page %s as not done", page_id)
        return True

    async def archive(
        self, client: AsyncClient, page_id: str, config: NotionConfig
    ) -> None:
        await client.pages.update(page_id=page_id, archived=True)
        logger.info("Archived Notion page %s", page_id)

    async def update_title(
        self, client: AsyncClient, page_id: str, title: str, config: NotionConfig
    ) -> bool:
        mapping = config.get_mapping(FieldRole.TITLE)
        if not mapping:
            logger.warning("No TITLE mapping, skipping title update for %s", page_id)
            return False
        await client.pages.update(
            page_id=page_id,
            properties={mapping.field_name: {"title": [{"text": {"content": title}}]}},
        )
        logger.info("Updated title of Notion page %s", page_id)
        return True

    async def update_description(
        self,
        client: AsyncClient,
        page_id: str,
        description: str | None,
        config: NotionConfig,
    ) -> bool:
        mapping = config.get_mapping(FieldRole.DESCRIPTION)
        if not mapping:
            return False
        await client.pages.update(
            page_id=page_id,
            properties={mapping.field_name: build_rich_text_property(description)},
        )
        logger.info("Updated description of Notion page %s", page_id)
        return True

    async def update_due_date(
        self,
        client: AsyncClient,
        page_id: str,
        due_date: date | None,
        config: NotionConfig,
    ) -> bool:
        mapping = config.get_mapping(FieldRole.DATE)
        if mapping is None or mapping.field_type != NotionFieldType.DATE:
            return False
        await client.pages.update(
            page_id=page_id,
            properties={
                mapping.field_name: {
                    "date": {"start": due_date.isoformat()} if due_date else None
                }
            },
        )
        return True

    async def update_project_relation(
        self,
        client: AsyncClient,
        page_id: str,
        config: NotionConfig,
        project_page_id: str | None,
    ) -> bool:
        mapping = config.get_mapping(FieldRole.PROJECT)
        if mapping is None or mapping.field_type != NotionFieldType.RELATION:
            return False
        relation = [{"id": project_page_id}] if project_page_id else []
        await client.pages.update(
            page_id=page_id,
            properties={mapping.field_name: {"relation": relation}},
        )
        return True

    def _build_done_properties(self, mapping: FieldMapping) -> dict:
        if mapping.field_type == NotionFieldType.CHECKBOX:
            return {mapping.field_name: {"checkbox": True}}

        done_value = mapping.done_values[0] if mapping.done_values else None
        if not done_value:
            return {}

        if mapping.field_type == NotionFieldType.SELECT:
            return {mapping.field_name: {"select": {"name": done_value}}}

        if mapping.field_type == NotionFieldType.STATUS:
            return {mapping.field_name: {"status": {"name": done_value}}}

        return {}

    def _build_not_done_properties(self, mapping: FieldMapping) -> dict:
        if mapping.field_type == NotionFieldType.CHECKBOX:
            return {mapping.field_name: {"checkbox": False}}

        not_done_value = mapping.extra_config.get("not_done_value")
        if not not_done_value:
            return {}

        if mapping.field_type == NotionFieldType.SELECT:
            return {mapping.field_name: {"select": {"name": not_done_value}}}

        if mapping.field_type == NotionFieldType.STATUS:
            return {mapping.field_name: {"status": {"name": not_done_value}}}

        return {}
