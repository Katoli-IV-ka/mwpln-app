from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class Task:
    """Локальная задача — первичное представление, живёт в таблице `tasks`."""

    user_id: int
    title: str
    id: int | None = None
    is_completed: bool = False
    project_id: int | None = None
    project_name: str | None = None
    project_emoji: str | None = None
    due_date: date | None = None
    description: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # Заполняется только при включённой синхронизации с Notion.
    notion_page_id: str | None = None
    notion_last_synced_at: datetime | None = None
    # Локальное изменение ещё не доехало до Notion.
    notion_dirty: bool = False
    # Проект был явно изменён пользователем и требует отдельной отправки.
    notion_project_dirty: bool = False
    # Локально архивирована при полном зеркале с Notion.
    is_archived: bool = False


@dataclass
class NotionTask:
    """Задача, прочитанная напрямую из Notion API.

    УСТАРЕЛА: остаётся только ради `/plan` и `TaskFetcher`, которые
    переезжают на локальные данные в фазе 2. Удаляется вместе с ними.
    """

    id: str
    title: str
    is_completed: bool = False
    project_name: str | None = None
    project_names: list[str] = field(default_factory=list)
    project_emojis: dict[str, str] = field(default_factory=dict)
    project_page_ids: list[str] = field(default_factory=list)
    created_time: datetime | None = None
    updated_time: datetime | None = None
    date: datetime | None = None
    description: str | None = None
