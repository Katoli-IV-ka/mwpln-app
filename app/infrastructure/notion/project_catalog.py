from __future__ import annotations

from dataclasses import dataclass

from notion_client import AsyncClient

from app.domain.entities.notion_config import NotionConfig
from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType
from app.infrastructure.notion.schema_reader import SchemaReader


@dataclass(frozen=True)
class ProjectCatalog:
    database_id: str | None
    data_source_id: str | None
    title_property: str

    @classmethod
    async def resolve(cls, client: AsyncClient, config: NotionConfig) -> ProjectCatalog | None:
        field = config.get_mapping(FieldRole.PROJECT)
        if field is None or field.field_type != NotionFieldType.RELATION:
            return None

        database_id = field.extra_config.get("relation_database_id")
        data_source_id = field.extra_config.get("relation_data_source_id")
        if not database_id and not data_source_id:
            fields = await SchemaReader().read_schema(client, config.database_id)
            target = next((item for item in fields if item.name == field.field_name), None)
            if target is not None:
                database_id = target.relation_database_id
                data_source_id = target.relation_data_source_id

        if database_id and database_id.replace("-", "") == config.database_id.replace("-", ""):
            return None
        schema = {}
        if not data_source_id:
            if not database_id:
                raise ValueError("Notion project relation has no target")
            schema = await client.databases.retrieve(database_id=database_id)
            sources = schema.get("data_sources", [])
            if len(sources) > 1:
                raise ValueError("Notion project relation needs a specific data source")
            if sources:
                data_source_id = sources[0]["id"]

        if data_source_id:
            schema = await SchemaReader.retrieve_data_source(client, data_source_id)
        title = next(
            (name for name, prop in schema.get("properties", {}).items() if prop.get("type") == "title"),
            None,
        )
        if title is None:
            raise ValueError("Notion projects have no title property")
        return cls(database_id, data_source_id, title)

    async def create_page(self, client: AsyncClient, name: str) -> str:
        parent = (
            {"type": "data_source_id", "data_source_id": self.data_source_id}
            if self.data_source_id else {"database_id": self.database_id}
        )
        page = await client.pages.create(
            parent=parent,
            properties={self.title_property: {"title": [{"text": {"content": name}}]}},
        )
        return page["id"]
