from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.domain.entities.field_mapping import FieldMapping
from app.domain.value_objects.field_role import FieldRole


@dataclass
class NotionConfig:
    id: int
    user_id: int
    database_id: str
    is_active: bool = True
    sync_ready: bool = True
    last_synced_at: datetime | None = None
    field_mappings: list[FieldMapping] = field(default_factory=list)

    def get_mapping(self, role: FieldRole) -> FieldMapping | None:
        for m in self.field_mappings:
            if m.role == role:
                return m
        return None
