from __future__ import annotations

from notion_client import AsyncClient


class ProjectUpdater:
    async def update_title(self, client: AsyncClient, page_id: str, title: str) -> None:
        page = await client.pages.retrieve(page_id=page_id)
        title_property = next(
            (
                name for name, prop in page.get("properties", {}).items()
                if prop.get("type") == "title"
            ),
            None,
        )
        if title_property is None:
            raise ValueError(f"Notion project page {page_id} has no title property")
        await client.pages.update(
            page_id=page_id,
            properties={
                title_property: {"title": [{"text": {"content": title}}]}
            },
        )
