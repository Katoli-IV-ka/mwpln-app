from __future__ import annotations

from collections import OrderedDict

from app.domain.entities.task import Task

NO_PROJECT_LABEL = "Без проекта"
TELEGRAM_MESSAGE_LIMIT = 4096
TRUNCATION_INDICATOR = "\n..."


def filter_incomplete(tasks: list[Task]) -> list[Task]:
    return [task for task in tasks if not task.is_completed]


def group_by_project(tasks: list[Task]) -> OrderedDict[str, list[Task]]:
    """Раскладывает задачи по проектам, сохраняя порядок внутри группы.

    Порядок задаёт репозиторий (`created_at DESC`) — здесь он не меняется.
    """
    groups: dict[str, list[Task]] = {}
    for task in tasks:
        key = task.project_name or NO_PROJECT_LABEL
        groups.setdefault(key, []).append(task)

    sorted_keys = sorted(groups.keys(), key=lambda k: (k == NO_PROJECT_LABEL, k))
    return OrderedDict((key, groups[key]) for key in sorted_keys)


def project_emoji(tasks: list[Task]) -> str | None:
    for task in tasks:
        if task.project_emoji:
            return task.project_emoji
    return None


def truncate_message(text: str, max_len: int = TELEGRAM_MESSAGE_LIMIT) -> str:
    if len(text) <= max_len:
        return text

    limit = max_len - len(TRUNCATION_INDICATOR)
    truncated = text[:limit]
    last_newline = truncated.rfind("\n")
    if last_newline > 0:
        truncated = truncated[:last_newline]
    return truncated + TRUNCATION_INDICATOR
