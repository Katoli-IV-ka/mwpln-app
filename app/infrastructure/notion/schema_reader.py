from __future__ import annotations

import logging
from dataclasses import dataclass, field

from notion_client import AsyncClient

from app.domain.exceptions import NotionAuthError, TableNotSuitableError
from app.domain.value_objects.notion_field_type import NotionFieldType

logger = logging.getLogger(__name__)

SUPPORTED_TYPES = {t.value for t in NotionFieldType}


@dataclass
class FieldInfo:
    name: str
    field_type: str
    options: list[str] = field(default_factory=list)
    relation_database_id: str | None = None
    relation_data_source_id: str | None = None
    relation_is_external: bool = False
    related_database_title: str | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "type": self.field_type,
            "options": self.options,
            "relation_database_id": self.relation_database_id,
            "relation_data_source_id": self.relation_data_source_id,
            "relation_is_external": self.relation_is_external,
            "related_database_title": self.related_database_title,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "FieldInfo":
        return cls(
            name=payload.get("name", ""),
            field_type=payload.get("type", ""),
            options=payload.get("options") or [],
            relation_database_id=payload.get("relation_database_id"),
            relation_data_source_id=payload.get("relation_data_source_id"),
            relation_is_external=bool(payload.get("relation_is_external", False)),
            related_database_title=payload.get("related_database_title"),
        )


class SchemaReader:
    async def read_schema(
        self, client: AsyncClient, database_id: str
    ) -> list[FieldInfo]:
        try:
            properties = await self._read_properties(client, database_id)
        except Exception as e:
            error_str = str(e).lower()
            if "unauthorized" in error_str or "forbidden" in error_str:
                raise NotionAuthError(
                    "Нет доступа к базе данных. Убедитесь, что интеграция добавлена к таблице."
                ) from e
            if "multiple data sources are not supported in this api version" in error_str:
                raise TableNotSuitableError(
                    "Текущая версия Notion API не поддерживает эту базу данных. "
                    "Обновите зависимости проекта и повторите /setup."
                ) from e
            raise

        fields: list[FieldInfo] = []
        related_db_titles: dict[str, str | None] = {}

        for name, prop in properties.items():
            prop_type = prop.get("type", "")
            if prop_type not in SUPPORTED_TYPES:
                continue

            options: list[str] = []
            relation_database_id = None
            relation_data_source_id = None
            relation_is_external = False
            related_database_title = None

            if prop_type == "select":
                options = [
                    opt["name"] for opt in prop.get("select", {}).get("options", [])
                ]
            elif prop_type == "status":
                options = [
                    opt["name"] for opt in prop.get("status", {}).get("options", [])
                ]
            elif prop_type == "relation":
                relation = prop.get("relation", {})
                relation_database_id = relation.get("database_id")
                relation_data_source_id = relation.get("data_source_id")
                relation_is_external = bool(
                    relation_database_id and relation_database_id != database_id
                )
                if relation_is_external and relation_database_id:
                    if relation_database_id not in related_db_titles:
                        related_db_titles[relation_database_id] = (
                            await self._resolve_database_title(
                                client, relation_database_id
                            )
                        )
                    related_database_title = related_db_titles[relation_database_id]

            fields.append(
                FieldInfo(
                    name=name,
                    field_type=prop_type,
                    options=options,
                    relation_database_id=relation_database_id,
                    relation_data_source_id=relation_data_source_id,
                    relation_is_external=relation_is_external,
                    related_database_title=related_database_title,
                )
            )

        return fields

    async def _read_properties(self, client: AsyncClient, database_id: str) -> dict:
        db = await client.databases.retrieve(database_id=database_id)
        properties = db.get("properties", {})
        if properties:
            return properties

        data_sources = db.get("data_sources", [])
        if not data_sources:
            return {}
        merged: dict = {}
        for source in data_sources:
            data_source_id = source.get("id")
            if not data_source_id:
                continue
            ds = await self._retrieve_data_source(client, data_source_id)
            for name, prop in (ds.get("properties") or {}).items():
                # Keep first occurrence to preserve a stable field type for a name.
                if name not in merged:
                    merged[name] = prop
        return merged

    @staticmethod
    async def _retrieve_data_source(client: AsyncClient, data_source_id: str) -> dict:
        if hasattr(client, "data_sources"):
            return await client.data_sources.retrieve(data_source_id=data_source_id)
        return await client.request(
            path=f"data_sources/{data_source_id}",
            method="get",
        )

    async def _resolve_database_title(
        self, client: AsyncClient, database_id: str
    ) -> str | None:
        try:
            db = await client.databases.retrieve(database_id=database_id)
        except Exception:
            return None

        title_rich_text = db.get("title") or []
        title = self._plain_text_from_rich_text(title_rich_text)
        return title or None

    @staticmethod
    def _plain_text_from_rich_text(items: list[dict]) -> str:
        if not items:
            return ""
        return "".join(item.get("plain_text", "") for item in items).strip()

    def filter_by_types(
        self, fields: list[FieldInfo], allowed_types: set[str]
    ) -> list[FieldInfo]:
        return [f for f in fields if f.field_type in allowed_types]
