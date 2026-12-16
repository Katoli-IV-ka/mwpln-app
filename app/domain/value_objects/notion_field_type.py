from __future__ import annotations

from enum import Enum


class NotionFieldType(str, Enum):
    TITLE = "title"
    CHECKBOX = "checkbox"
    SELECT = "select"
    STATUS = "status"
    DATE = "date"
    RELATION = "relation"
    RICH_TEXT = "rich_text"
