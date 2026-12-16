from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from notion_client import AsyncClient

from app.domain.entities.field_mapping import FieldMapping
from app.domain.entities.notion_config import NotionConfig
from app.domain.entities.task import NotionTask
from app.domain.exceptions import SchemaChangedError
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType

# ВНИМАНИЕ: с фазы 2 у этого модуля нет потребителей — задачи живут в локальной
# БД. Он не мёртвый код: это Notion-адаптер, который включается в фазе 3
# (двусторонняя синхронизация). Не удалять.

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_DELAYS = [1, 2, 4]


class TaskFetcher:
    async def fetch_tasks(
        self, client: AsyncClient, config: NotionConfig
    ) -> list[NotionTask]:
        pages = await self._query_all_pages(client, config)
        tasks: list[NotionTask] = []
        project_title_cache: dict[str, tuple[str, str | None]] = {}
        for page in pages:
            try:
                task = await self._map_page_to_task(
                    client,
                    page,
                    config,
                    project_title_cache,
                )
                tasks.append(task)
            except KeyError as e:
                raise SchemaChangedError(field_name=str(e)) from e
        return tasks

    async def _query_all_pages(
        self, client: AsyncClient, config: NotionConfig
    ) -> list[dict]:
        source_kind, source_id = await self._resolve_query_source(client, config)
        all_pages: list[dict] = []
        start_cursor = None

        while True:
            response = await self._query_with_retry(
                client, source_kind, source_id, start_cursor
            )
            all_pages.extend(response.get("results", []))

            if not response.get("has_more"):
                break
            start_cursor = response.get("next_cursor")

        return all_pages

    async def _query_with_retry(
        self,
        client: AsyncClient,
        source_kind: str,
        source_id: str,
        start_cursor: str | None,
    ) -> dict:
        kwargs: dict = {
            "page_size": 100,
            "sorts": [{"timestamp": "created_time", "direction": "descending"}],
        }
        if source_kind == "database":
            kwargs["database_id"] = source_id
        else:
            kwargs["data_source_id"] = source_id
        if start_cursor:
            kwargs["start_cursor"] = start_cursor

        for attempt in range(MAX_RETRIES):
            try:
                if source_kind == "database":
                    return await client.databases.query(**kwargs)
                data_source_id = kwargs["data_source_id"]
                body = {k: v for k, v in kwargs.items() if k != "data_source_id"}
                if hasattr(client, "data_sources"):
                    return await client.data_sources.query(**kwargs)
                return await client.request(
                    path=f"data_sources/{data_source_id}/query",
                    method="post",
                    body=body,
                )
            except Exception as e:
                error_str = str(e).lower()
                is_retryable = any(
                    code in error_str for code in ["429", "500", "502", "503"]
                )
                if is_retryable and attempt < MAX_RETRIES - 1:
                    delay = RETRY_DELAYS[attempt]
                    logger.warning(
                        "Notion API error (attempt %d/%d), retrying in %ds: %s",
                        attempt + 1, MAX_RETRIES, delay, e,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise

    async def _resolve_query_source(
        self, client: AsyncClient, config: NotionConfig
    ) -> tuple[str, str]:
        database_id = config.database_id
        db = await client.databases.retrieve(database_id=database_id)
        data_sources = db.get("data_sources", [])
        if data_sources:
            required_fields = {m.field_name for m in config.field_mappings}
            fallback_id = None
            for source in data_sources:
                data_source_id = source.get("id")
                if not data_source_id:
                    continue
                if fallback_id is None:
                    fallback_id = data_source_id
                ds = await self._retrieve_data_source(client, data_source_id)
                props = set((ds.get("properties") or {}).keys())
                if required_fields.issubset(props):
                    return "data_source", data_source_id
            if fallback_id:
                return "data_source", fallback_id
        return "database", database_id

    @staticmethod
    async def _retrieve_data_source(client: AsyncClient, data_source_id: str) -> dict:
        if hasattr(client, "data_sources"):
            return await client.data_sources.retrieve(data_source_id=data_source_id)
        return await client.request(
            path=f"data_sources/{data_source_id}",
            method="get",
        )

    async def _map_page_to_task(
        self,
        client: AsyncClient,
        page: dict,
        config: NotionConfig,
        project_title_cache: dict[str, tuple[str, str | None]],
    ) -> NotionTask:
        props = page.get("properties", {})
        page_id = page["id"]
        created_time = self._parse_datetime(page.get("created_time"))
        updated_time = self._parse_datetime(page.get("last_edited_time"))

        title_mapping = config.get_mapping(FieldRole.TITLE)
        title = self._extract_title(props, title_mapping)

        status_mapping = config.get_mapping(FieldRole.STATUS)
        is_completed = self._check_completed(props, status_mapping)

        project_mapping = config.get_mapping(FieldRole.PROJECT)
        project_name, project_names, project_emojis, project_page_ids = await self._extract_project(
            client, props, project_mapping, project_title_cache
        )

        date_mapping = config.get_mapping(FieldRole.DATE)
        date = self._extract_date(props, date_mapping)

        description_mapping = config.get_mapping(FieldRole.DESCRIPTION)
        description = self._extract_description(props, description_mapping)

        return NotionTask(
            id=page_id,
            title=title,
            is_completed=is_completed,
            project_name=project_name,
            project_names=project_names,
            project_emojis=project_emojis,
            project_page_ids=project_page_ids,
            created_time=created_time,
            updated_time=updated_time,
            date=date,
            description=description,
        )

    def _extract_title(
        self, props: dict, mapping: FieldMapping | None
    ) -> str:
        if not mapping:
            raise SchemaChangedError("title", "Маппинг поля названия отсутствует.")
        prop = props.get(mapping.field_name)
        if prop is None:
            raise SchemaChangedError(mapping.field_name)
        title_items = prop.get("title", [])
        return "".join(item.get("plain_text", "") for item in title_items).strip() or "Без названия"

    def _extract_description(
        self, props: dict, mapping: FieldMapping | None
    ) -> str | None:
        if not mapping:
            return None
        prop = props.get(mapping.field_name)
        if prop is None:
            raise SchemaChangedError(mapping.field_name)
        value = "".join(item.get("plain_text", "") for item in prop.get("rich_text", []))
        return value or None

    def _check_completed(
        self, props: dict, mapping: FieldMapping | None
    ) -> bool:
        if not mapping:
            return False
        prop = props.get(mapping.field_name)
        if prop is None:
            raise SchemaChangedError(mapping.field_name)

        if mapping.field_type == NotionFieldType.CHECKBOX:
            return bool(prop.get("checkbox"))
        elif mapping.field_type in (NotionFieldType.SELECT, NotionFieldType.STATUS):
            value_obj = prop.get(mapping.field_type.value)
            if value_obj is None:
                return False
            value_name = value_obj.get("name", "")
            return value_name in mapping.done_values
        return False

    async def _extract_project(
        self,
        client: AsyncClient,
        props: dict,
        mapping: FieldMapping | None,
        project_title_cache: dict[str, tuple[str, str | None]],
    ) -> tuple[str | None, list[str], dict[str, str], list[str]]:
        if not mapping:
            return None, [], {}, []
        prop = props.get(mapping.field_name)
        if prop is None:
            raise SchemaChangedError(mapping.field_name)

        if mapping.field_type == NotionFieldType.SELECT:
            select_val = prop.get("select")
            if select_val:
                name = select_val.get("name")
                return name, [name] if name else [], {}, []
            return None, [], {}, []
        elif mapping.field_type == NotionFieldType.RELATION:
            relations = prop.get("relation", [])
            relation_ids = [
                r.get("id") for r in relations
                if isinstance(r, dict) and r.get("id")
            ]
            project_refs = await self._resolve_relation_projects(
                client, relation_ids, project_title_cache
            )
            project_names = [title for title, _ in project_refs]
            if project_names:
                project_emojis = {
                    title: emoji for title, emoji in project_refs if emoji
                }
                return project_names[0], project_names, project_emojis, relation_ids
            return None, [], {}, relation_ids
        return None, [], {}, []

    async def _resolve_relation_projects(
        self,
        client: AsyncClient,
        page_ids: list[str],
        project_title_cache: dict[str, tuple[str, str | None]],
    ) -> list[tuple[str, str | None]]:
        projects: list[tuple[str, str | None]] = []
        for page_id in page_ids:
            title, emoji = await self._resolve_page_project(
                client, page_id, project_title_cache
            )
            if title:
                projects.append((title, emoji))
        return projects

    async def _resolve_page_project(
        self,
        client: AsyncClient,
        page_id: str,
        project_title_cache: dict[str, tuple[str, str | None]],
    ) -> tuple[str, str | None]:
        if page_id in project_title_cache:
            return project_title_cache[page_id]

        try:
            page = await client.pages.retrieve(page_id=page_id)
            title = self._extract_page_title(page)
            emoji = self._extract_page_icon_emoji(page)
        except Exception:
            title = ""
            emoji = None

        if not title:
            short_id = page_id.split("-", 1)[0]
            title = f"Без названия ({short_id})"

        project_title_cache[page_id] = (title, emoji)
        return title, emoji

    def _extract_page_title(self, page: dict) -> str:
        properties = page.get("properties", {})
        for prop in properties.values():
            if prop.get("type") != "title":
                continue
            title_items = prop.get("title", [])
            text = "".join(item.get("plain_text", "") for item in title_items).strip()
            if text:
                return text
        return ""

    def _extract_page_icon_emoji(self, page: dict) -> str | None:
        icon = page.get("icon")
        if not isinstance(icon, dict):
            return None
        if icon.get("type") != "emoji":
            return None
        emoji = icon.get("emoji")
        return emoji if isinstance(emoji, str) and emoji else None

    def _extract_date(
        self, props: dict, mapping: FieldMapping | None
    ) -> datetime | None:
        if not mapping:
            return None
        prop = props.get(mapping.field_name)
        if prop is None:
            return None
        date_obj = prop.get("date")
        if date_obj and date_obj.get("start"):
            return self._parse_datetime(date_obj["start"])
        return None

    @staticmethod
    def _parse_datetime(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            return None
