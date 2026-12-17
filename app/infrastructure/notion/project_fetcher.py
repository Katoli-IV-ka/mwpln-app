from __future__ import annotations

from dataclasses import dataclass

from notion_client import AsyncClient


@dataclass(frozen=True)
class NotionProjectPage:
    id: str
    title: str


class ProjectPageFetcher:
    """Читает страницы базы, на которую указывает Relation-поле задач."""

    async def fetch_pages(
        self,
        client: AsyncClient,
        database_id: str | None,
        data_source_id: str | None = None,
    ) -> list[NotionProjectPage]:
        pages: list[NotionProjectPage] = []
        cursor: str | None = None
        while True:
            kwargs: dict = {"page_size": 100}
            if cursor:
                kwargs["start_cursor"] = cursor
            if data_source_id:
                if hasattr(client, "data_sources"):
                    response = await client.data_sources.query(
                        data_source_id=data_source_id, **kwargs
                    )
                else:
                    response = await client.request(
                        path=f"data_sources/{data_source_id}/query",
                        method="post",
                        body=kwargs,
                    )
            else:
                response = await client.databases.query(
                    database_id=database_id, **kwargs
                )
            pages.extend(self._to_page(page) for page in response.get("results", []))
            if not response.get("has_more"):
                return pages
            cursor = response.get("next_cursor")

    @staticmethod
    def _to_page(page: dict) -> NotionProjectPage:
        page_id = page["id"]
        title = ""
        for prop in page.get("properties", {}).values():
            if prop.get("type") != "title":
                continue
            title = "".join(
                item.get("plain_text", "") for item in prop.get("title", [])
            ).strip()
            break
        if not title:
            title = f"Без названия ({page_id[:8]})"
        return NotionProjectPage(id=page_id, title=title)
