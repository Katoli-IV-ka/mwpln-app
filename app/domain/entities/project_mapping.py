from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProjectMapping:
    project_id: int
    config_id: int
    notion_project_page_id: str | None
    name_dirty: bool = False
