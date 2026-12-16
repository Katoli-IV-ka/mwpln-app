from __future__ import annotations

import logging
from datetime import date

from notion_client import AsyncClient

from app.domain.entities.field_mapping import FieldMapping
from app.domain.entities.notion_config import NotionConfig
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType
from app.infrastructure.notion.rich_text import build_rich_text_property

logger = logging.getLogger(__name__)


class TaskCreator:
    async def create(
        self,
        client: AsyncClient,
        config: NotionConfig,
        title: str,
        project_page_id: str | None = None,
        due_date: date | None = None,
        is_completed: bool = False,
        description: str | None = None,
    ) -> str:
        """Создаёт страницу в Notion и возвращает её page_id."""
        properties = self._build_properties(
            config, title, project_page_id, due_date, is_completed, description
        )
        response = await client.pages.create(
            parent=await self._resolve_parent(client, config),
            properties=properties,
        )
        page_id: str = response["id"]
        logger.info("Created Notion page %s: %s", page_id, title)
        return page_id

    def _build_properties(
        self,
        config: NotionConfig,
        title: str,
        project_page_id: str | None,
        due_date: date | None,
        is_completed: bool,
        description: str | None,
    ) -> dict:
        title_mapping = config.get_mapping(FieldRole.TITLE)
        if not title_mapping:
            raise ValueError("NotionConfig has no TITLE mapping")

        properties: dict = {
            title_mapping.field_name: {"title": [{"text": {"content": title}}]}
        }

        description_mapping = config.get_mapping(FieldRole.DESCRIPTION)
        if description and description_mapping:
            properties[description_mapping.field_name] = build_rich_text_property(
                description
            )

        if project_page_id:
            project_mapping = config.get_mapping(FieldRole.PROJECT)
            if project_mapping and project_mapping.field_type == NotionFieldType.RELATION:
                properties[project_mapping.field_name] = {
                    "relation": [{"id": project_page_id}]
                }

        if due_date:
            date_mapping = config.get_mapping(FieldRole.DATE)
            if date_mapping:
                properties[date_mapping.field_name] = {
                    "date": {"start": due_date.isoformat()}
                }

        if is_completed:
            status_mapping = config.get_mapping(FieldRole.STATUS)
            if status_mapping:
                done = self._build_done_value(status_mapping)
                if done:
                    properties[status_mapping.field_name] = done

        return properties

    async def _resolve_parent(
        self, client: AsyncClient, config: NotionConfig
    ) -> dict[str, str]:
        """Выбирает конкретный data source для multi-source базы Notion.

        Старые и обычные базы по-прежнему принимают database_id. Если Notion
        сообщает несколько data source, database_id больше нельзя использовать
        как parent при создании страницы.
        """
        database = await client.databases.retrieve(database_id=config.database_id)
        if not isinstance(database, dict):
            return {"database_id": config.database_id}
        data_sources = database.get("data_sources", [])
        if not isinstance(data_sources, list) or not data_sources:
            return {"database_id": config.database_id}

        required_fields = {mapping.field_name for mapping in config.field_mappings}
        fallback_id: str | None = None
        for source in data_sources:
            data_source_id = source.get("id") if isinstance(source, dict) else None
            if not data_source_id:
                continue
            fallback_id = fallback_id or data_source_id
            details = await self._retrieve_data_source(client, data_source_id)
            properties = set((details.get("properties") or {}).keys())
            if required_fields.issubset(properties):
                return {"data_source_id": data_source_id}

        if fallback_id:
            return {"data_source_id": fallback_id}
        return {"database_id": config.database_id}

    @staticmethod
    async def _retrieve_data_source(client: AsyncClient, data_source_id: str) -> dict:
        if hasattr(client, "data_sources"):
            return await client.data_sources.retrieve(data_source_id=data_source_id)
        return await client.request(path=f"data_sources/{data_source_id}", method="get")

    @staticmethod
    def _build_done_value(mapping: FieldMapping) -> dict | None:
        if mapping.field_type == NotionFieldType.CHECKBOX:
            return {"checkbox": True}
        done_value = mapping.done_values[0] if mapping.done_values else None
        if not done_value:
            return None
        if mapping.field_type == NotionFieldType.SELECT:
            return {"select": {"name": done_value}}
        if mapping.field_type == NotionFieldType.STATUS:
            return {"status": {"name": done_value}}
        return None
