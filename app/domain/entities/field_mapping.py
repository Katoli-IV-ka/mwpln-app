from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.value_objects.field_role import FieldRole
from app.domain.value_objects.notion_field_type import NotionFieldType


@dataclass
class FieldMapping:
    role: FieldRole
    field_name: str
    field_type: NotionFieldType
    extra_config: dict = field(default_factory=dict)

    @property
    def done_values(self) -> list[str]:
        return self.extra_config.get("done_values", [])
