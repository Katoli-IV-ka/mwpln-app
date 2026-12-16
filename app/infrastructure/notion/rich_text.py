from __future__ import annotations

NOTION_RICH_TEXT_CHUNK_SIZE = 2_000


def build_rich_text_property(value: str | None) -> dict[str, list[dict]]:
    if not value:
        return {"rich_text": []}
    return {
        "rich_text": [
            {"text": {"content": value[index:index + NOTION_RICH_TEXT_CHUNK_SIZE]}}
            for index in range(0, len(value), NOTION_RICH_TEXT_CHUNK_SIZE)
        ]
    }
