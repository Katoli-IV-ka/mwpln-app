from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Feature = Literal["notion", "ai", "habits", "projects", "inbox"]
FEATURES: tuple[Feature, ...] = ("notion", "ai", "habits", "projects", "inbox")


@dataclass(frozen=True)
class UserProfile:
    user_id: int
    display_name: str | None = None
    timezone: str = "Europe/Minsk"
    language: str = "ru"
    enabled_features: frozenset[Feature] = frozenset()


@dataclass(frozen=True)
class Project:
    id: int | None
    user_id: int
    name: str
    is_archived: bool = False
    emoji: str | None = None
