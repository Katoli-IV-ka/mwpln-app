from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app import messages
from app.application.use_cases.task_actions import TaskActionsUseCase
from app.domain.entities.task import Task
from app.domain.services.task_grouper import project_emoji
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.llm.first_step import FirstStepGenerator
from app.infrastructure.llm.task_content_generator import TaskContentGenerator
from app.infrastructure.llm.voice_transcriber import VoiceTranscriber
from app.infrastructure.sync.notion_sync import NotionSync
from app.infrastructure.telegram.rich_messages import RichMessageClient
from app.presentation.rich_renderers import (
    render_task_sections_presentation,
    render_tasks_presentation,
)
from app.presentation.task_groups import (
    GroupedTasks,
    group_active_tasks,
    group_tasks,
    group_title,
)
from app.transport.fsm.task_states import TaskEditStates
from app.transport.input_lifecycle import (
    INPUT_ORIGIN_CHAT_ID,
    INPUT_ORIGIN_MESSAGE_ID,
    INPUT_PROMPT_CHAT_ID,
    INPUT_PROMPT_MESSAGE_ID,
    begin_input,
    delete_input_prompt,
    finish_input,
)
from app.transport.keyboards.calendar import build_month_keyboard

logger = logging.getLogger(__name__)
router = Router()

TASK_BUTTONS_PER_ROW = 5
RECENT_TASKS_WINDOW = timedelta(days=7)


# ─── Рендер и клавиатуры ──────────────────────────────────────────────────────


def _tasks_keyboard(
    grouped: GroupedTasks,
    current_index: int,
    *,
    projects_enabled: bool = True,
    visible_task_ids: frozenset[int] | None = None,
    recent_tasks: list[Task] | None = None,
) -> InlineKeyboardMarkup | None:
    project_names = list(grouped.keys())
    if not project_names:
        return None

    current_index = _normalize_project_index(current_index, project_names)
    rows: list[list[InlineKeyboardButton]] = []
    if projects_enabled:
        rows.append(
            [
                InlineKeyboardButton(
                    text=getattr(grouped, "emojis", {}).get(name)
                    or project_emoji(grouped[name])
                    or messages.PROJECT_FALLBACK_EMOJI,
                    callback_data=f"tasks_project:{index}",
                )
                for index, name in enumerate(project_names)
            ]
        )

    selected_tasks = grouped[project_names[current_index]]
    numbered_tasks = [*selected_tasks, *(recent_tasks or [])]
    task_buttons = [
        InlineKeyboardButton(
            text=str(number),
            callback_data=f"tasks_open:{current_index}:{task.id}",
        )
        for number, task in enumerate(numbered_tasks, start=1)
        if task.id is not None
        and (visible_task_ids is None or task.id in visible_task_ids)
    ]
    recent_expanded = recent_tasks is not None
    task_buttons.append(
        InlineKeyboardButton(
            text="#",
            callback_data=(
                f"tasks_recent:close:{current_index}"
                if recent_expanded else f"tasks_recent:open:{current_index}"
            ),
        )
    )
    rows.extend(_balanced_button_rows(task_buttons, TASK_BUTTONS_PER_ROW))
    if not rows:
        return None
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _balanced_button_rows(
    buttons: list[InlineKeyboardButton], max_per_row: int
) -> list[list[InlineKeyboardButton]]:
    if not buttons:
        return []

    # Минимальное число рядов при заданном max_per_row, затем равномерная раскладка.
    row_count = (len(buttons) + max_per_row - 1) // max_per_row
    base_size = len(buttons) // row_count
    extra = len(buttons) % row_count
    rows: list[list[InlineKeyboardButton]] = []
    offset = 0
    for row_index in range(row_count):
        row_size = base_size + (1 if row_index < extra else 0)
        rows.append(buttons[offset : offset + row_size])
        offset += row_size
    return rows


def _task_action_keyboard(
    project_index: int,
    task_id: int,
    is_completed: bool,
    *,
    ai_enabled: bool = True,
    projects_enabled: bool = True,
) -> InlineKeyboardMarkup:
    toggle_label = (
        messages.Tasks.BUTTON_ACTIVE if is_completed else messages.Tasks.BUTTON_DONE
    )
    actions = [
        InlineKeyboardButton(text=toggle_label, callback_data=f"tasks_toggle:{project_index}:{task_id}"),
        InlineKeyboardButton(text=messages.Tasks.BUTTON_EDIT, callback_data=f"tasks_edit:{project_index}:{task_id}"),
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_DESCRIPTION,
            callback_data=f"tasks_description:{project_index}:{task_id}",
        ),
        InlineKeyboardButton(text=messages.Tasks.BUTTON_DUE_DATE, callback_data=f"tasks_date_start:{project_index}:{task_id}"),
    ]
    if projects_enabled:
        actions.append(InlineKeyboardButton(text=messages.Tasks.BUTTON_CHANGE_PROJECT, callback_data=f"tasks_change_project:{project_index}:{task_id}"))
    if ai_enabled:
        actions.extend([
            InlineKeyboardButton(text=messages.Tasks.BUTTON_SMART, callback_data=f"tasks_ai:smart:{project_index}:{task_id}"),
            InlineKeyboardButton(text=messages.Tasks.BUTTON_SIMPLE_STEPS, callback_data=f"tasks_ai:steps:{project_index}:{task_id}"),
        ])
    actions.append(InlineKeyboardButton(text=messages.Tasks.BUTTON_DELETE, callback_data=f"tasks_delete:{project_index}:{task_id}"))
    rows = [actions, [InlineKeyboardButton(text=messages.Tasks.BUTTON_BACK, callback_data=f"tasks_project:{project_index}")]]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _normalize_project_index(index: int, project_names: list[str]) -> int:
    if not project_names or index < 0 or index >= len(project_names):
        return 0
    return index


def _render_project_view(
    grouped: GroupedTasks,
    project_index: int,
    *,
    projects_enabled: bool = True,
    recent_tasks: list[Task] | None = None,
) -> tuple[list[dict], InlineKeyboardMarkup | None]:
    project_names = list(grouped.keys())
    project_index = _normalize_project_index(project_index, project_names)
    project_name = project_names[project_index]
    tasks = grouped[project_name]
    title = group_title(grouped, project_index, projects_enabled=projects_enabled)
    presentation = render_task_sections_presentation(
        tasks,
        title,
        recent_tasks=recent_tasks,
        empty_text=messages.Tasks.project_empty(project_name) if not tasks else None,
        recent_title=messages.Tasks.RECENT_TITLE,
        recent_empty_text=messages.Tasks.RECENT_EMPTY,
    )
    return presentation.blocks, _tasks_keyboard(
        grouped,
        project_index,
        projects_enabled=projects_enabled,
        visible_task_ids=presentation.visible_item_ids,
        recent_tasks=recent_tasks,
    )


def _render_task_details(
    grouped: GroupedTasks,
    project_index: int,
    task_id: int,
    *,
    projects_enabled: bool = True,
    ai_enabled: bool = True,
    recent_tasks: list[Task] | None = None,
) -> tuple[list[dict], InlineKeyboardMarkup | None] | None:
    found = _find_task(grouped, project_index, task_id)
    if found is None:
        for candidate_index in range(len(grouped)):
            found = _find_task(grouped, candidate_index, task_id)
            if found is not None:
                project_index = candidate_index
                break
    if found is None and recent_tasks is not None:
        project_names = list(grouped.keys())
        if not project_names:
            return None
        normalized_index = _normalize_project_index(project_index, project_names)
        for recent_number, task in enumerate(recent_tasks, start=1):
            if task.id != task_id:
                continue
            title = group_title(
                grouped, normalized_index, projects_enabled=projects_enabled
            )
            presentation = render_tasks_presentation(
                [task],
                title,
                start_number=len(grouped[project_names[normalized_index]]) + recent_number,
            )
            keyboard = _task_action_keyboard(
                normalized_index,
                task_id,
                task.is_completed,
                ai_enabled=ai_enabled,
                projects_enabled=projects_enabled,
            )
            return presentation.blocks, keyboard
    if found is None:
        return None
    project_name, task, number = found
    title = group_title(grouped, project_index, projects_enabled=projects_enabled)
    presentation = render_tasks_presentation([task], title, start_number=number)
    keyboard = None
    if task_id in presentation.visible_item_ids:
        keyboard = _task_action_keyboard(
            project_index,
            task_id,
            task.is_completed,
            ai_enabled=ai_enabled,
            projects_enabled=projects_enabled,
        )
    return presentation.blocks, keyboard


def _find_task(
    grouped: GroupedTasks, project_index: int, task_id: int
) -> tuple[str, Task, int] | None:
    project_names = list(grouped.keys())
    if project_index < 0 or project_index >= len(project_names):
        return None
    project_name = project_names[project_index]
    for number, task in enumerate(grouped[project_name], start=1):
        if task.id == task_id:
            return project_name, task, number
    return None


def _parse_action(data: str, prefix: str) -> tuple[int, int] | None:
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != prefix:
        return None
    try:
        return int(parts[1]), int(parts[2])
    except ValueError:
        return None


def _parse_project_selection(data: str) -> tuple[int, int, int | None] | None:
    parts = data.split(":")
    if len(parts) != 4 or parts[0] != "tasks_set_project":
        return None
    try:
        project_id = None if parts[3] == "none" else int(parts[3])
        return int(parts[1]), int(parts[2]), project_id
    except ValueError:
        return None


def _parse_four_part_action(data: str, prefix: str) -> tuple[str, int, int] | None:
    parts = data.split(":")
    if len(parts) != 4 or parts[0] != prefix:
        return None
    try:
        return parts[1], int(parts[2]), int(parts[3])
    except ValueError:
        return None


def _description_edit_keyboard(project_index: int, task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_BACK,
            callback_data=f"tasks_open:{project_index}:{task_id}",
        ),
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_CLEAR_DESCRIPTION,
            callback_data=f"tasks_description_clear:{project_index}:{task_id}",
        ),
    ]])


def _voice_description_confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_REPLACE,
            callback_data="tasks_description_voice:replace",
        ),
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_ADD,
            callback_data="tasks_description_voice:add",
        ),
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_CANCEL,
            callback_data="tasks_description_voice:cancel",
        ),
    ]])


def _date_keyboard(project_index: int, task_id: int, year: int, month: int) -> InlineKeyboardMarkup:
    year, month = _normalize_month(year, month)
    return build_month_keyboard(
        year, month,
        day_callback=lambda value: f"tasks_date_pick:{value.isoformat()}:{project_index}:{task_id}",
        previous_callback=f"tasks_date_month:{year}:{month - 1}:{project_index}:{task_id}",
        next_callback=f"tasks_date_month:{year}:{month + 1}:{project_index}:{task_id}",
        clear_callback=f"tasks_date_clear:{project_index}:{task_id}",
        back_callback=f"tasks_open:{project_index}:{task_id}",
    )


def _normalize_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 0 else (year + 1, 1) if month == 13 else (year, month)


def _ai_preview_keyboard(kind: str, project_index: int, task_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=messages.Tasks.BUTTON_APPLY, callback_data=f"tasks_ai_apply:{kind}:{project_index}:{task_id}"),
        InlineKeyboardButton(text=messages.Tasks.BUTTON_BACK, callback_data=f"tasks_open:{project_index}:{task_id}"),
    ]])


# ─── Команда /tasks ───────────────────────────────────────────────────────────


@router.message(Command("tasks"))
async def cmd_tasks(
    message: Message,
    task_repo: TaskRepo,
    user_repo: UserRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not message.from_user:
        return

    # tasks.user_id — внешний ключ на users.id, а /tasks может быть вызван
    # раньше /start, поэтому пользователя создаём здесь же.
    await user_repo.get_or_create(message.from_user.id, message.from_user.username)

    projects_enabled = await profile_repo.is_enabled(message.from_user.id, "projects")
    grouped = await _load_task_groups(
        task_repo,
        message.from_user.id,
        projects_enabled=projects_enabled,
        projects=(
            await project_repo.list_active(message.from_user.id)
            if projects_enabled and project_repo is not None else None
        ),
    )
    if not grouped or not any(grouped[name] for name in grouped):
        recent_tasks = await task_repo.list_recently_completed(
            message.from_user.id, _recent_since()
        )
        if grouped and recent_tasks:
            blocks, keyboard = _render_project_view(
                grouped, 0, projects_enabled=projects_enabled
            )
            await rich_messages.send(
                chat_id=message.chat.id,
                blocks=blocks,
                reply_markup=_reply_markup(keyboard),
            )
            return
        await rich_messages.send(
            chat_id=message.chat.id,
            blocks=[{"type": "paragraph", "text": messages.Tasks.EMPTY}],
            reply_markup=None,
        )
        return

    blocks, keyboard = _render_project_view(
        grouped, 0, projects_enabled=projects_enabled
    )
    await rich_messages.send(
        chat_id=message.chat.id,
        blocks=blocks,
        reply_markup=_reply_markup(keyboard),
    )


@router.callback_query(F.data.startswith("tasks_recent:"))
async def on_recent_tasks_toggle(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    parsed = _parse_recent_toggle(callback.data or "")
    if parsed is None:
        await callback.answer()
        return

    mode, project_index = parsed
    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    projects = (
        await project_repo.list_active(callback.from_user.id)
        if projects_enabled and project_repo is not None else None
    )
    grouped = await _load_task_groups(
        task_repo,
        callback.from_user.id,
        projects_enabled=projects_enabled,
        projects=projects,
    )
    if not grouped:
        await _safe_edit(
            callback,
            rich_messages,
            [{"type": "paragraph", "text": messages.Tasks.EMPTY}],
            None,
        )
        await callback.answer()
        return

    recent_tasks = (
        await _load_recent_tasks_for_group(
            task_repo,
            callback.from_user.id,
            grouped,
            project_index,
            projects_enabled=projects_enabled,
            projects=projects,
        )
        if mode == "open" else None
    )
    blocks, keyboard = _render_project_view(
        grouped,
        project_index,
        projects_enabled=projects_enabled,
        recent_tasks=recent_tasks,
    )
    await _safe_edit(callback, rich_messages, blocks, keyboard)
    await callback.answer()


# ─── Переключение проекта / возврат из карточки ───────────────────────────────


@router.callback_query(F.data.startswith("tasks_project:"))
async def on_project_switch(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not callback.data:
        await callback.answer()
        return

    try:
        project_index = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer()
        return

    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    grouped = await _load_task_groups(
        task_repo,
        callback.from_user.id,
        projects_enabled=projects_enabled,
        projects=(
            await project_repo.list_active(callback.from_user.id)
            if projects_enabled and project_repo is not None else None
        ),
    )
    if not grouped:
        await _safe_edit(
            callback,
            rich_messages,
            [{"type": "paragraph", "text": messages.Tasks.EMPTY}],
            None,
        )
        await callback.answer()
        return

    blocks, keyboard = _render_project_view(
        grouped, project_index, projects_enabled=projects_enabled
    )
    await _safe_edit(callback, rich_messages, blocks, keyboard)
    await callback.answer()


# ─── Открытие карточки задачи ─────────────────────────────────────────────────


@router.callback_query(F.data.startswith("tasks_open:"))
async def on_task_open(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_open")
    if parsed is None:
        await callback.answer()
        return

    project_index, task_id = parsed
    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    ai_enabled = await profile_repo.is_enabled(callback.from_user.id, "ai")
    projects = (
        await project_repo.list_active(callback.from_user.id)
        if projects_enabled and project_repo is not None else None
    )
    grouped = await _load_task_groups(
        task_repo,
        callback.from_user.id,
        projects_enabled=projects_enabled,
        projects=projects,
    )
    rendered = _render_task_details(
        grouped,
        project_index,
        task_id,
        projects_enabled=projects_enabled,
        ai_enabled=ai_enabled,
    )
    if rendered is None:
        recent_tasks = await _load_recent_tasks_for_group(
            task_repo,
            callback.from_user.id,
            grouped,
            project_index,
            projects_enabled=projects_enabled,
            projects=projects,
        )
        rendered = _render_task_details(
            grouped,
            project_index,
            task_id,
            projects_enabled=projects_enabled,
            ai_enabled=ai_enabled,
            recent_tasks=recent_tasks,
        )
    if rendered is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    blocks, keyboard = rendered
    await _safe_edit(callback, rich_messages, blocks, keyboard)
    await callback.answer()


# ─── Переключение статуса ─────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("tasks_change_project:"))
async def on_task_change_project(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    project_repo: ProjectRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_change_project")
    if parsed is None:
        await callback.answer()
        return
    if not await profile_repo.is_enabled(callback.from_user.id, "projects"):
        await callback.answer("Сначала включите Проекты в /settings.", show_alert=True)
        return
    project_index, task_id = parsed
    if await task_repo.get(callback.from_user.id, task_id) is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    projects = await project_repo.list_active(callback.from_user.id)
    rows = [[
        *[
            InlineKeyboardButton(
                text=project.emoji,
                callback_data=f"tasks_set_project:{project_index}:{task_id}:{project.id}",
            )
            for project in projects if project.id is not None and getattr(project, "emoji", None)
        ],
        InlineKeyboardButton(
            text="📁",
            callback_data=f"tasks_set_project:{project_index}:{task_id}:none",
        ),
    ]]
    rows.append([
        InlineKeyboardButton(
            text=messages.Tasks.BUTTON_BACK,
            callback_data=f"tasks_open:{project_index}:{task_id}",
        )
    ])
    await _safe_edit(
        callback,
        rich_messages,
        [{"type": "paragraph", "text": messages.Tasks.PROJECT_PROMPT}],
        InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("tasks_set_project:"))
async def on_task_set_project(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    project_repo: ProjectRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_project_selection(callback.data or "")
    if parsed is None:
        await callback.answer()
        return
    if not await profile_repo.is_enabled(callback.from_user.id, "projects"):
        await callback.answer("Сначала включите Проекты в /settings.", show_alert=True)
        return
    _old_index, task_id, project_id = parsed
    updated = await TaskActionsUseCase(
        task_repo, notion_sync, project_repo
    ).set_project(callback.from_user.id, task_id, project_id)
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    grouped = await _load_task_groups(
        task_repo,
        callback.from_user.id,
        projects_enabled=True,
        projects=await project_repo.list_active(callback.from_user.id),
    )
    actual_index = next(
        (
            index for index, tasks in enumerate(grouped.values())
            if any(task.id == task_id for task in tasks)
        ),
        None,
    )
    if actual_index is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    ai_enabled = await profile_repo.is_enabled(callback.from_user.id, "ai")
    rendered = _render_task_details(
        grouped, actual_index, task_id, projects_enabled=True, ai_enabled=ai_enabled
    )
    if rendered is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    blocks, keyboard = rendered
    await _safe_edit(callback, rich_messages, blocks, keyboard)
    await callback.answer("Проект изменён")


@router.callback_query(F.data.startswith("tasks_toggle:"))
async def on_task_toggle(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_toggle")
    if parsed is None:
        await callback.answer()
        return

    project_index, task_id = parsed
    updated = await TaskActionsUseCase(task_repo, notion_sync).toggle_completed(
        user_id=callback.from_user.id, task_id=task_id
    )
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    await _show_project_after_change(
        callback, task_repo, project_index, profile_repo, rich_messages, project_repo
    )
    await callback.answer(
        messages.Tasks.TOAST_DONE
        if updated.is_completed
        else messages.Tasks.TOAST_ACTIVE
    )


# ─── Удаление ─────────────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("tasks_delete:"))
async def on_task_delete(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_delete")
    if parsed is None:
        await callback.answer()
        return

    project_index, task_id = parsed
    deleted = await TaskActionsUseCase(task_repo, notion_sync).delete(
        user_id=callback.from_user.id, task_id=task_id
    )
    if not deleted:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    await _show_project_after_change(
        callback, task_repo, project_index, profile_repo, rich_messages, project_repo
    )
    await callback.answer(messages.Tasks.TOAST_DELETED)


# ─── Первый шаг ───────────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("tasks_step:"))
async def on_task_first_step(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    first_step_generator: FirstStepGenerator,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not await profile_repo.is_enabled(callback.from_user.id, "ai"):
        await callback.answer(
            "Сначала включите AI-помощник в /settings.", show_alert=True
        )
        return
    parsed = _parse_action(callback.data or "", "tasks_step")
    if parsed is None:
        await callback.answer()
        return

    _, task_id = parsed
    task = await task_repo.get(callback.from_user.id, task_id)
    if task is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    await callback.answer()
    step = await first_step_generator.generate(
        title=task.title, project_name=task.project_name
    )
    if step and callback.message:
        # Намеренно отдельным сообщением: результат должен остаться в чате,
        # даже если пользователь уйдёт «Назад» с карточки задачи.
        await rich_messages.send(
            chat_id=callback.message.chat.id,
            blocks=[{"type": "paragraph", "text": f"→ Первый шаг: {step}"}],
            reply_markup=None,
        )


# ─── Переименование ───────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("tasks_ai:"))
async def on_task_ai_preview(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    task_content_generator: TaskContentGenerator,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_four_part_action(callback.data or "", "tasks_ai")
    if parsed is None or not callback.message:
        await callback.answer()
        return
    kind, project_index, task_id = parsed
    if kind not in {"smart", "steps"} or not await profile_repo.is_enabled(callback.from_user.id, "ai"):
        await callback.answer("Сначала включите AI-помощник в /settings.", show_alert=True)
        return
    task = await task_repo.get(callback.from_user.id, task_id)
    if task is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    generated = (
        await task_content_generator.generate_smart_description(task.title, task.project_name, task.description)
        if kind == "smart"
        else await task_content_generator.generate_simple_steps(task.title, task.project_name, task.description)
    )
    if not generated:
        await callback.answer(messages.Tasks.AI_FAILED, show_alert=True)
        return
    await state.set_state(TaskEditStates.waiting_ai_apply)
    await state.update_data(generated_description=generated, task_id=task_id, project_index=project_index)
    await _safe_edit(callback, rich_messages, [{"type": "paragraph", "text": f"{messages.Tasks.AI_PREVIEW}\n\n{generated}"}], _ai_preview_keyboard(kind, project_index, task_id))
    await callback.answer()


@router.callback_query(F.data.startswith("tasks_ai_apply:"))
async def on_task_ai_apply(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_four_part_action(callback.data or "", "tasks_ai_apply")
    if parsed is None or not callback.message:
        await callback.answer()
        return
    _kind, project_index, task_id = parsed
    if not await profile_repo.is_enabled(callback.from_user.id, "ai"):
        await callback.answer("Сначала включите AI-помощник в /settings.", show_alert=True)
        return
    data = await state.get_data()
    generated = data.get("generated_description")
    if data.get("task_id") != task_id or not generated:
        await callback.answer("Предпросмотр устарел. Запустите AI ещё раз.", show_alert=True)
        return
    updated = await TaskActionsUseCase(task_repo, notion_sync).update_description(callback.from_user.id, task_id, generated)
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    await state.clear()
    await _refresh_task_card(user_id=callback.from_user.id, task_id=task_id, project_index=project_index, chat_id=callback.message.chat.id, message_id=callback.message.message_id, task_repo=task_repo, profile_repo=profile_repo, rich_messages=rich_messages)
    await callback.answer("Описание обновлено")


@router.callback_query(F.data.startswith("tasks_edit:"))
async def on_task_edit_start(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_edit")
    if parsed is None:
        await callback.answer()
        return

    project_index, task_id = parsed
    task = await task_repo.get(callback.from_user.id, task_id)
    if task is None or not callback.message:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    await begin_input(
        callback.message,
        state,
        TaskEditStates.waiting_title,
        messages.Tasks.EDIT_PROMPT,
        project_index=project_index,
        task_id=task_id,
    )
    await callback.answer()


@router.message(TaskEditStates.waiting_title)
async def on_task_edit_title(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not message.text or not message.from_user:
        return

    data = await finish_input(message.bot, state)

    task_id = data.get("task_id")
    project_index = data.get("project_index", 0)
    chat_id = data.get(INPUT_ORIGIN_CHAT_ID, data.get("chat_id"))
    message_id = data.get(INPUT_ORIGIN_MESSAGE_ID, data.get("message_id"))
    if task_id is None or chat_id is None or message_id is None:
        return

    await TaskActionsUseCase(task_repo, notion_sync).rename(
        user_id=message.from_user.id, task_id=task_id, title=message.text
    )

    await _refresh_task_card(
        user_id=message.from_user.id,
        task_id=task_id,
        project_index=project_index,
        chat_id=chat_id,
        message_id=message_id,
        task_repo=task_repo,
        profile_repo=profile_repo,
        rich_messages=rich_messages,
    )


# ─── Описание ─────────────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("tasks_date_start:"))
async def on_task_date_start(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_date_start")
    if parsed is None or not callback.message:
        await callback.answer()
        return
    project_index, task_id = parsed
    if await task_repo.get(callback.from_user.id, task_id) is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    profile = await profile_repo.get_or_create(callback.from_user.id)
    today = datetime.now(ZoneInfo(profile.timezone)).date()
    await state.update_data(project_index=project_index, task_id=task_id)
    await _safe_edit(callback, rich_messages, [{"type": "paragraph", "text": "Выберите дату:"}], _date_keyboard(project_index, task_id, today.year, today.month))
    await callback.answer()


@router.callback_query(F.data.startswith("tasks_date_pick:"))
async def on_task_date_pick(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 4 or parts[0] != "tasks_date_pick" or not callback.message:
        await callback.answer()
        return
    try:
        due_date, project_index, task_id = date.fromisoformat(parts[1]), int(parts[2]), int(parts[3])
    except ValueError:
        await callback.answer()
        return
    updated = await TaskActionsUseCase(task_repo, notion_sync).update_due_date(callback.from_user.id, task_id, due_date)
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    await state.clear()
    await _refresh_task_card(user_id=callback.from_user.id, task_id=task_id, project_index=project_index, chat_id=callback.message.chat.id, message_id=callback.message.message_id, task_repo=task_repo, profile_repo=profile_repo, rich_messages=rich_messages)
    await callback.answer("Дата изменена")


@router.callback_query(F.data.startswith("tasks_date_month:"))
async def on_task_date_month(callback: CallbackQuery, profile_repo: ProfileRepo, rich_messages: RichMessageClient) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 5 or parts[0] != "tasks_date_month" or not callback.message:
        await callback.answer(); return
    try:
        year, month, project_index, task_id = map(int, parts[1:])
        year, month = _normalize_month(year, month)
    except ValueError:
        await callback.answer(); return
    await _safe_edit(callback, rich_messages, [{"type": "paragraph", "text": "Выберите дату:"}], _date_keyboard(project_index, task_id, year, month))
    await callback.answer()


@router.callback_query(F.data == "calendar_ignore")
async def on_calendar_ignore(callback: CallbackQuery) -> None:
    await callback.answer()

@router.callback_query(F.data.startswith("tasks_date_clear:"))
async def on_task_date_clear(callback: CallbackQuery, state: FSMContext, task_repo: TaskRepo, notion_sync: NotionSync, profile_repo: ProfileRepo, rich_messages: RichMessageClient) -> None:
    parsed = _parse_action(callback.data or "", "tasks_date_clear")
    if parsed is None or not callback.message:
        await callback.answer(); return
    project_index, task_id = parsed
    updated = await TaskActionsUseCase(task_repo, notion_sync).update_due_date(callback.from_user.id, task_id, None)
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True); return
    await state.clear()
    await _refresh_task_card(user_id=callback.from_user.id, task_id=task_id, project_index=project_index, chat_id=callback.message.chat.id, message_id=callback.message.message_id, task_repo=task_repo, profile_repo=profile_repo, rich_messages=rich_messages)
    await callback.answer("Дата изменена")


@router.callback_query(F.data.startswith("tasks_description:"))
async def on_task_description_start(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_description")
    if parsed is None:
        await callback.answer()
        return

    project_index, task_id = parsed
    task = await task_repo.get(callback.from_user.id, task_id)
    if task is None or not callback.message:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    await begin_input(
        callback.message,
        state,
        TaskEditStates.waiting_description,
        messages.Tasks.DESCRIPTION_PROMPT,
        project_index=project_index,
        task_id=task_id,
    )
    await callback.answer()


@router.message(F.voice, TaskEditStates.waiting_description)
async def on_task_edit_description_voice(
    message: Message,
    state: FSMContext,
    voice_transcriber: VoiceTranscriber,
) -> None:
    if not message.voice or not message.from_user:
        return

    try:
        telegram_file = await message.bot.get_file(message.voice.file_id)
        buffer = BytesIO()
        await message.bot.download(telegram_file, destination=buffer)
        transcript = await voice_transcriber.transcribe(
            buffer.getvalue(), message.voice.mime_type or "audio/ogg"
        )
    except Exception:
        logger.exception("Task description voice transcription failed")
        await message.answer(messages.Capture.VOICE_RETRY)
        return

    if not transcript:
        await message.answer(messages.Capture.VOICE_RETRY)
        return

    await delete_input_prompt(message.bot, state)
    preview = await message.answer(
        messages.Tasks.voice_description_preview(transcript),
        reply_markup=_voice_description_confirmation_keyboard(),
    )
    await state.set_state(TaskEditStates.waiting_voice_description_confirmation)
    await state.update_data(
        voice_description_transcript=transcript,
        **{
            INPUT_PROMPT_CHAT_ID: preview.chat.id,
            INPUT_PROMPT_MESSAGE_ID: preview.message_id,
        },
    )


def _append_voice_description(description: str | None, transcript: str) -> str:
    bullet = f"- {transcript}"
    if not description:
        return bullet
    separator = "" if description.endswith("\n") else "\n"
    return f"{description}{separator}{bullet}"


@router.callback_query(F.data.startswith("tasks_description_voice:"))
async def on_task_voice_description_confirmation(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    action = (callback.data or "").removeprefix("tasks_description_voice:")
    data = await state.get_data()
    transcript = data.get("voice_description_transcript")
    if (
        action not in {"replace", "add", "cancel"}
        or await state.get_state()
        != TaskEditStates.waiting_voice_description_confirmation.state
        or not callback.message
        or not isinstance(transcript, str)
        or not transcript
        or data.get("task_id") is None
    ):
        await callback.answer("Действие устарело.")
        return

    data = await finish_input(callback.bot, state)
    task_id = data["task_id"]
    project_index = data.get("project_index", 0)
    chat_id = data.get(INPUT_ORIGIN_CHAT_ID)
    message_id = data.get(INPUT_ORIGIN_MESSAGE_ID)
    if chat_id is None or message_id is None:
        await callback.answer("Действие устарело.")
        return

    if action == "cancel":
        await _refresh_task_card(
            user_id=callback.from_user.id,
            task_id=task_id,
            project_index=project_index,
            chat_id=chat_id,
            message_id=message_id,
            task_repo=task_repo,
            profile_repo=profile_repo,
            rich_messages=rich_messages,
        )
        await callback.answer("Отменено.")
        return

    if action == "add":
        task = await task_repo.get(callback.from_user.id, task_id)
        if task is None:
            await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
            return
        description = _append_voice_description(task.description, transcript)
    else:
        description = transcript

    updated = await TaskActionsUseCase(task_repo, notion_sync).update_description(
        user_id=callback.from_user.id,
        task_id=task_id,
        description=description,
    )
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return
    await _refresh_task_card(
        user_id=callback.from_user.id,
        task_id=task_id,
        project_index=project_index,
        chat_id=chat_id,
        message_id=message_id,
        task_repo=task_repo,
        profile_repo=profile_repo,
        rich_messages=rich_messages,
    )
    await callback.answer()


@router.message(TaskEditStates.waiting_description)
async def on_task_edit_description(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not message.text or not message.from_user:
        return

    data = await finish_input(message.bot, state)

    task_id = data.get("task_id")
    project_index = data.get("project_index", 0)
    chat_id = data.get(INPUT_ORIGIN_CHAT_ID, data.get("chat_id"))
    message_id = data.get(INPUT_ORIGIN_MESSAGE_ID, data.get("message_id"))
    if task_id is None or chat_id is None or message_id is None:
        return

    updated = await TaskActionsUseCase(task_repo, notion_sync).update_description(
        user_id=message.from_user.id, task_id=task_id, description=message.text
    )
    if updated is None:
        return

    await _refresh_task_card(
        user_id=message.from_user.id,
        task_id=task_id,
        project_index=project_index,
        chat_id=chat_id,
        message_id=message_id,
        task_repo=task_repo,
        profile_repo=profile_repo,
        rich_messages=rich_messages,
    )


@router.callback_query(F.data.startswith("tasks_description_clear:"))
async def on_task_description_clear(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:
    parsed = _parse_action(callback.data or "", "tasks_description_clear")
    if parsed is None:
        await callback.answer()
        return

    project_index, task_id = parsed
    updated = await TaskActionsUseCase(task_repo, notion_sync).update_description(
        user_id=callback.from_user.id, task_id=task_id, description=None
    )
    if updated is None:
        await callback.answer(messages.Tasks.NOT_FOUND, show_alert=True)
        return

    if callback.message:
        await _refresh_task_card(
            user_id=callback.from_user.id,
            task_id=task_id,
            project_index=project_index,
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            task_repo=task_repo,
            profile_repo=profile_repo,
            rich_messages=rich_messages,
        )
    await callback.answer(messages.Tasks.TOAST_DESCRIPTION_CLEARED)


# ─── Вспомогательное ──────────────────────────────────────────────────────────


async def build_task_card(
    *,
    user_id: int,
    task_id: int,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo | None = None,
    heading: str | None = None,
) -> tuple[list[dict], dict | None] | None:
    """Build the current task card with controls valid for the user's profile."""
    projects_enabled = await profile_repo.is_enabled(user_id, "projects")
    ai_enabled = await profile_repo.is_enabled(user_id, "ai")
    projects = (
        await project_repo.list_active(user_id)
        if projects_enabled and project_repo is not None
        else None
    )
    grouped = await _load_task_groups(
        task_repo,
        user_id,
        projects_enabled=projects_enabled,
        projects=projects,
    )
    rendered = _render_task_details(
        grouped,
        project_index=0,
        task_id=task_id,
        projects_enabled=projects_enabled,
        ai_enabled=ai_enabled,
    )
    if rendered is None:
        return None

    blocks, keyboard = rendered
    if heading is not None:
        blocks[0] = {"type": "heading", "text": heading, "size": 2}
    return blocks, _reply_markup(keyboard)


async def _refresh_task_card(
    *,
    user_id: int,
    task_id: int,
    project_index: int,
    chat_id: int,
    message_id: int,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
) -> None:

    projects_enabled = await profile_repo.is_enabled(user_id, "projects")
    ai_enabled = await profile_repo.is_enabled(user_id, "ai")
    grouped = await _load_task_groups(
        task_repo, user_id, projects_enabled=projects_enabled
    )
    rendered = _render_task_details(
        grouped,
        project_index,
        task_id,
        projects_enabled=projects_enabled,
        ai_enabled=ai_enabled,
    )
    if rendered is not None:
        blocks, keyboard = rendered
    elif grouped:
        blocks, keyboard = _render_project_view(
            grouped, project_index, projects_enabled=projects_enabled
        )
    else:
        blocks, keyboard = [{"type": "paragraph", "text": messages.Tasks.EMPTY}], None

    try:
        await rich_messages.edit(
            chat_id=chat_id,
            message_id=message_id,
            blocks=blocks,
            reply_markup=_reply_markup(keyboard),
        )
    except Exception:
        logger.debug("Task card was not updated after a task change")


async def _show_project_after_change(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    project_index: int,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    grouped = await _load_task_groups(
        task_repo,
        callback.from_user.id,
        projects_enabled=projects_enabled,
        projects=(
            await project_repo.list_active(callback.from_user.id)
            if projects_enabled and project_repo is not None
            else None
        ),
    )
    if not grouped:
        await _safe_edit(
            callback,
            rich_messages,
            [{"type": "paragraph", "text": messages.Tasks.EMPTY}],
            None,
        )
        return
    blocks, keyboard = _render_project_view(
        grouped, project_index, projects_enabled=projects_enabled
    )
    await _safe_edit(callback, rich_messages, blocks, keyboard)


async def _load_task_groups(
    task_repo: TaskRepo,
    user_id: int,
    *,
    projects_enabled: bool,
    projects: list | None = None,
) -> GroupedTasks:
    return group_active_tasks(
        await task_repo.list_active(user_id),
        projects_enabled=projects_enabled,
        projects=projects,
    )


def _parse_recent_toggle(data: str) -> tuple[str, int] | None:
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != "tasks_recent" or parts[1] not in {"open", "close"}:
        return None
    try:
        return parts[1], int(parts[2])
    except ValueError:
        return None


def _recent_since() -> datetime:
    return datetime.now(timezone.utc) - RECENT_TASKS_WINDOW


async def _load_recent_tasks_for_group(
    task_repo: TaskRepo,
    user_id: int,
    grouped: GroupedTasks,
    project_index: int,
    *,
    projects_enabled: bool,
    projects: list | None = None,
) -> list[Task]:
    project_names = list(grouped.keys())
    if not project_names:
        return []
    project_index = _normalize_project_index(project_index, project_names)
    recent_grouped = group_tasks(
        await task_repo.list_recently_completed(user_id, _recent_since()),
        projects_enabled=projects_enabled,
        projects=projects,
    )
    project_name = project_names[project_index]
    return recent_grouped[project_name] if project_name in recent_grouped else []


def _reply_markup(keyboard: InlineKeyboardMarkup | None) -> dict | None:
    if keyboard is None:
        return None
    return keyboard.model_dump(exclude_none=True)


async def _safe_edit(
    callback: CallbackQuery,
    rich_messages: RichMessageClient,
    blocks: list[dict],
    keyboard: InlineKeyboardMarkup | None,
) -> None:
    if not callback.message:
        return
    try:
        await rich_messages.edit(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            blocks=blocks,
            reply_markup=_reply_markup(keyboard),
        )
    except Exception:
        logger.debug("Tasks message was not modified")


async def _delete_silently(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        logger.debug("Could not delete user message")
