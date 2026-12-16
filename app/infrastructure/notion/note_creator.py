from __future__ import annotations

from notion_client import AsyncClient

from app.domain.entities.note import Note
from app.domain.entities.note_notion_config import NoteNotionConfig
from app.infrastructure.notion.rich_text import build_rich_text_property


class NoteNotionCreator:
    async def create_page(
        self, client: AsyncClient, config: NoteNotionConfig, note: Note
    ) -> str:
        response = await client.pages.create(
            parent=await self._resolve_parent(client, config),
            properties={
                config.title_field: {"title": [{"text": {"content": note.title}}]},
                config.content_field: build_rich_text_property(note.content),
            },
        )
        return response["id"]

    async def append_image(
        self, client: AsyncClient, page_id: str, file_upload_id: str
    ) -> str:
        response = await client.blocks.children.append(
            block_id=page_id,
            children=[{
                "object": "block",
                "type": "image",
                "image": {"type": "file_upload", "file_upload": {"id": file_upload_id}},
            }],
        )
        results = response.get("results") or []
        if not results or not results[0].get("id"):
            raise RuntimeError("Notion did not return an image block ID")
        return results[0]["id"]

    async def _resolve_parent(
        self, client: AsyncClient, config: NoteNotionConfig
    ) -> dict[str, str]:
        database = await client.databases.retrieve(database_id=config.database_id)
        if not isinstance(database, dict):
            return {"database_id": config.database_id}
        data_sources = database.get("data_sources", [])
        if not isinstance(data_sources, list) or not data_sources:
            return {"database_id": config.database_id}

        required = {config.title_field, config.content_field}
        fallback_id: str | None = None
        for source in data_sources:
            source_id = source.get("id") if isinstance(source, dict) else None
            if not source_id:
                continue
            fallback_id = fallback_id or source_id
            details = await self._retrieve_data_source(client, source_id)
            if required.issubset((details.get("properties") or {}).keys()):
                return {"data_source_id": source_id}
        return {"data_source_id": fallback_id} if fallback_id else {"database_id": config.database_id}

    @staticmethod
    async def _retrieve_data_source(client: AsyncClient, data_source_id: str) -> dict:
        if hasattr(client, "data_sources"):
            return await client.data_sources.retrieve(data_source_id=data_source_id)
        return await client.request(path=f"data_sources/{data_source_id}", method="get")
