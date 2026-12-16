"""Shared project grouping and titles for task-list rich messages."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

from app import messages
from app.domain.entities.profile import Project
from app.domain.entities.task import Task
from app.domain.services.task_grouper import filter_incomplete, group_by_project, project_emoji


@dataclass
class GroupedTasks:
    groups: OrderedDict[str, list[Task]]
    emojis: dict[str, str | None]

    def __bool__(self) -> bool:
        return bool(self.groups)

    def __iter__(self):
        return iter(self.groups)

    def __len__(self) -> int:
        return len(self.groups)

    def __getitem__(self, name: str) -> list[Task]:
        return self.groups[name]

    def keys(self):
        return self.groups.keys()

    def values(self):
        return self.groups.values()


def group_active_tasks(
    tasks: list[Task], *, projects_enabled: bool, projects: list[Project] | None = None
) -> GroupedTasks:
    """Group current tasks exactly as the task list presents them."""
    return group_tasks(
        filter_incomplete(tasks),
        projects_enabled=projects_enabled,
        projects=projects,
    )


def group_tasks(
    tasks: list[Task], *, projects_enabled: bool, projects: list[Project] | None = None
) -> GroupedTasks:
    """Group arbitrary tasks with the same project catalogue rules as `/tasks`."""
    if not projects_enabled:
        groups = OrderedDict((("Мои задачи", tasks),)) if tasks else OrderedDict()
        return GroupedTasks(groups, {"Мои задачи": project_emoji(tasks)})
    if projects is None:
        groups = group_by_project(tasks) if tasks else OrderedDict()
        return GroupedTasks(
            groups, {name: project_emoji(items) for name, items in groups.items()}
        )

    groups: OrderedDict[str, list[Task]] = OrderedDict(
        (project.name, []) for project in projects if project.id is not None
    )
    by_id = {project.id: project.name for project in projects if project.id is not None}
    by_normalized_name = {
        project.name.strip().casefold(): project.name
        for project in projects if project.id is not None
    }
    unassigned: list[Task] = []
    for task in tasks:
        name = by_id.get(task.project_id)
        if name is None and task.project_name:
            name = by_normalized_name.get(task.project_name.strip().casefold())
        if name is None:
            unassigned.append(task)
        else:
            groups[name].append(task)
    groups["Без проекта"] = unassigned
    emojis = {
        project.name: getattr(project, "emoji", None)
        for project in projects if project.id is not None
    }
    emojis["Без проекта"] = None
    return GroupedTasks(groups, emojis)


def normalize_group_index(index: int, groups: GroupedTasks) -> int:
    """Fall back to the first live group after a stale callback."""
    return index if 0 <= index < len(groups) else 0


def group_title(groups: GroupedTasks, index: int, *, projects_enabled: bool) -> str:
    if not projects_enabled:
        return "Мои задачи"
    group_name = list(groups)[normalize_group_index(index, groups)]
    return (
        f"{getattr(groups, 'emojis', {}).get(group_name) or project_emoji(groups[group_name]) or messages.PROJECT_FALLBACK_EMOJI} "
        f"{group_name}"
    )
