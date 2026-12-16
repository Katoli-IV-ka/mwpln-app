from __future__ import annotations

from enum import Enum


class FieldRole(str, Enum):
    TITLE = "title"
    STATUS = "status"
    DATE = "date"
    PROJECT = "project"
    DESCRIPTION = "description"
