from __future__ import annotations

from html import escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import AbstractSet

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app import messages
from app.application.use_cases.complete_plan_item import CompletePlanItemUseCase
from app.application.use_cases.plan_draft import PlanDraftUseCase
from app.application.use_cases.prepare_plan import PreparePlanUseCase
from app.domain.entities.day_plan import DayPlan
from app.domain.entities.habit import Habit
from app.domain.entities.plan_draft import PlanDraft
from app.domain.entities.task import Task
from app.domain.services.task_grouper import project_emoji
from app.domain.exceptions import BotDomainError
from app.infrastructure.database.repositories.day_plan_repo import DayPlanRepo
from app.infrastructure.database.repositories.habit_repo import HabitRepo
from app.infrastructure.database.repositories.plan_draft_repo import PlanDraftRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.llm.plan_processor import PlanProcessor
from app.infrastructure.telegram.rich_messages import RichMessageClient
from app.presentation.rich_renderers import (
    render_empty_day_prompt,
    render_existing_plan_preview,
    render_plan_presentation,
    render_plan_prompt,
    render_plan_review,
)
from app.presentation.task_groups import (
    group_active_tasks,
    group_title,
    normalize_group_index,
)
from app.transport.fsm.plan_states import PlanStates

logger = logging.getLogger(__name__)
router = Router()

PLAN_BUTTONS_PER_ROW = 5


def _tomorrow() -> date:
    return date.today() + timedelta(days=1)


def _build_done_keyboard(
    plan: DayPlan, *, visible_item_ids: AbstractSet[int] | None = None
) -> InlineKeyboardMarkup | None:
    """Give every persisted action the same compact, numbered control."""
    buttons = [
        InlineKeyboardButton(
            text=str(item.number), callback_data=f"plan_done:{item.id}"
        )
        for block in plan.blocks
        for item in block.items
        if item.id is not None
        and item.number is not None
        and (visible_item_ids is None or item.id in visible_item_ids)
    ]
    if not buttons:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=_balanced_button_rows(buttons, PLAN_BUTTONS_PER_ROW)
    )


def _balanced_button_rows(
    buttons: list[InlineKeyboardButton], max_per_row: int
) -> list[list[InlineKeyboardButton]]:
    row_count = (len(buttons) + max_per_row - 1) // max_per_row
    base_size, extra = divmod(len(buttons), row_count)
    rows: list[list[InlineKeyboardButton]] = []
    offset = 0
    for row_index in range(row_count):
        row_size = base_size + (1 if row_index < extra else 0)
        rows.append(buttons[offset : offset + row_size])
        offset += row_size
    return rows


def _reply_markup(keyboard: InlineKeyboardMarkup | None) -> dict | None:
    if keyboard is None:
        return None
    return keyboard.model_dump(exclude_none=True)


def _recreate_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=messages.Plan.BUTTON_RECREATE,
                    callback_data="plan_recreate:yes",
                ),
                InlineKeyboardButton(
                    text=messages.Plan.BUTTON_KEEP,
                    callback_data="plan_recreate:no",
                ),
            ]
        ]
    )


def _plan_prompt_keyboard(
    draft: PlanDraft,
    groups,
    *,
    projects_enabled: bool,
    group_index: int,
    show_help: bool,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if projects_enabled and groups:
        rows.append(
            [
                InlineKeyboardButton(
                    text=getattr(groups, "emojis", {}).get(name)
                    or project_emoji(groups[name])
                    or messages.PROJECT_FALLBACK_EMOJI,
                    callback_data=(
                        f"plan_project:{draft.id}:{index}:{int(show_help)}"
                    ),
                )
                for index, name in enumerate(groups)
            ]
        )
    action = "hide" if show_help else "show"
    text = messages.Plan.BUTTON_HIDE_HELP if show_help else messages.Plan.BUTTON_HELP
    rows.append(
        [
            InlineKeyboardButton(
                text=text,
                callback_data=f"plan_help:{draft.id}:{group_index}:{action}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _render_plan_prompt(
    tasks: list[Task],
    draft: PlanDraft,
    *,
    projects_enabled: bool,
    projects: list | None = None,
    group_index: int,
    show_help: bool,
) -> tuple[list[dict], InlineKeyboardMarkup]:
    groups = group_active_tasks(
        tasks, projects_enabled=projects_enabled, projects=projects
    )
    if not groups or not any(groups[name] for name in groups):
        return (
            render_plan_prompt(
                [], show_help=show_help, title=messages.Plan.PROMPT_TITLE,
                instruction=messages.Plan.PROMPT_INSTRUCTION,
            ),
            _plan_prompt_keyboard(
                draft,
                groups,
                projects_enabled=False,
                group_index=0,
                show_help=show_help,
            ),
        )

    group_index = normalize_group_index(group_index, groups)
    group_name = list(groups)[group_index]
    return (
        render_plan_prompt(
            groups[group_name],
            show_help=show_help,
            title=messages.Plan.PROMPT_TITLE,
            instruction=messages.Plan.PROMPT_INSTRUCTION,
            empty_text=(
                messages.Tasks.project_empty(group_name)
                if not groups[group_name] else None
            ),
        ),
        _plan_prompt_keyboard(
            draft,
            groups,
            projects_enabled=projects_enabled,
            group_index=group_index,
            show_help=show_help,
        ),
    )


def _review_keyboard(draft: PlanDraft) -> InlineKeyboardMarkup | None:
    if draft.id is None:
        return None
    buttons = [
        InlineKeyboardButton(
            text=messages.Plan.BUTTON_CANCEL,
            callback_data=f"plan_cancel:{draft.id}",
        )
    ]
    if draft.validation_error is None:
        buttons.append(
            InlineKeyboardButton(
                text=messages.Plan.BUTTON_CONFIRM,
                callback_data=f"plan_confirm:{draft.id}:{draft.revision}",
            )
        )
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def _single_button(text: str, callback_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=callback_data)]
        ]
    )


def _make_draft_use_case(
    plan_draft_repo: PlanDraftRepo,
    day_plan_repo: DayPlanRepo,
    task_repo: TaskRepo,
    plan_processor: PlanProcessor,
    profile_repo: ProfileRepo,
) -> PlanDraftUseCase:
    return PlanDraftUseCase(
        draft_repo=plan_draft_repo,
        prepare_plan=PreparePlanUseCase(
            task_repo=task_repo,
            plan_processor=plan_processor,
            profile_repo=profile_repo,
        ),
        day_plan_repo=day_plan_repo,
    )


class WaitingPlanDraftFilter(BaseFilter):
    """Recover the one pending input draft after a bot restart."""

    async def __call__(
        self, message: Message, plan_draft_repo: PlanDraftRepo
    ) -> bool:
        if not message.text or not message.from_user:
            return False
        draft = await plan_draft_repo.get_waiting_input(
            message.from_user.id, message.chat.id
        )
        return draft is not None


async def _start_planning(
    *,
    user_id: int,
    chat_id: int,
    plan_date: date,
    state: FSMContext,
    task_repo: TaskRepo,
    project_repo: ProjectRepo | None,
    profile_repo: ProfileRepo,
    draft_use_case: PlanDraftUseCase,
) -> tuple[PlanDraft, list[dict], InlineKeyboardMarkup]:
    draft = await draft_use_case.start(user_id, plan_date, chat_id)
    tasks = await task_repo.list_active(user_id)
    await state.update_data(plan_date=plan_date.isoformat())
    await state.set_state(PlanStates.waiting_plan_text)
    projects_enabled = await profile_repo.is_enabled(user_id, "projects")
    blocks, keyboard = _render_plan_prompt(
        tasks,
        draft,
        projects_enabled=projects_enabled,
        projects=(
            await project_repo.list_active(user_id)
            if projects_enabled and project_repo is not None else None
        ),
        group_index=0,
        show_help=False,
    )
    return draft, blocks, keyboard


async def _planned_date_from_state(state: FSMContext) -> date:
    data = await state.get_data()
    value = data.get("plan_date")
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return _tomorrow()


# ─── Команда /plan ────────────────────────────────────────────────────────────


@router.message(Command("plan"))
async def cmd_plan(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    user_repo: UserRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not message.from_user:
        return

    user_id = message.from_user.id
    await user_repo.get_or_create(user_id, message.from_user.username)
    tomorrow = _tomorrow()
    existing = await day_plan_repo.get_plan_for_date(user_id, tomorrow)
    if existing:
        await rich_messages.send(
            chat_id=message.chat.id,
            blocks=render_existing_plan_preview(existing),
            reply_markup=_reply_markup(_recreate_keyboard()),
        )
        return

    draft, blocks, keyboard = await _start_planning(
        user_id=user_id,
        chat_id=message.chat.id,
        plan_date=tomorrow,
        state=state,
        task_repo=task_repo,
        project_repo=project_repo,
        profile_repo=profile_repo,
        draft_use_case=_make_draft_use_case(
            plan_draft_repo,
            day_plan_repo,
            task_repo,
            plan_processor,
            profile_repo,
        ),
    )
    await rich_messages.send(
        chat_id=message.chat.id,
        blocks=blocks,
        reply_markup=_reply_markup(keyboard),
    )


# ─── Предыдущий план и инструкция ─────────────────────────────────────────────


@router.callback_query(F.data.startswith("plan_recreate:"))
async def on_plan_recreate(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return

    answer = callback.data.split(":", 1)[1]
    if answer != "yes":
        await _safe_rich_edit_message(
            rich_messages,
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            blocks=[{"type": "paragraph", "text": messages.Plan.KEPT}],
            keyboard=None,
        )
        await callback.answer()
        return

    existing = await day_plan_repo.get_plan_for_date(callback.from_user.id, _tomorrow())
    if existing and existing.id:
        await day_plan_repo.delete_plan(existing.id)

    draft, blocks, keyboard = await _start_planning(
        user_id=callback.from_user.id,
        chat_id=callback.message.chat.id,
        plan_date=_tomorrow(),
        state=state,
        task_repo=task_repo,
        project_repo=project_repo,
        profile_repo=profile_repo,
        draft_use_case=_make_draft_use_case(
            plan_draft_repo,
            day_plan_repo,
            task_repo,
            plan_processor,
            profile_repo,
        ),
    )
    await _safe_rich_edit_message(
        rich_messages,
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        blocks=blocks,
        keyboard=keyboard,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("plan_help:"))
async def on_plan_help(
    callback: CallbackQuery,
    plan_draft_repo: PlanDraftRepo,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        _, draft_id_raw, group_index_raw, action = callback.data.split(":", 3)
        draft_id = int(draft_id_raw)
        group_index = int(group_index_raw)
    except ValueError:
        await callback.answer()
        return
    if action not in {"show", "hide"}:
        await callback.answer()
        return

    draft = await plan_draft_repo.get_by_id(callback.from_user.id, draft_id)
    if draft is None or draft.status != "awaiting_input":
        await callback.answer(messages.Plan.DRAFT_STALE, show_alert=True)
        return

    show_help = action == "show"
    tasks = await task_repo.list_active(callback.from_user.id)
    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    blocks, keyboard = _render_plan_prompt(
        tasks,
        draft,
        projects_enabled=projects_enabled,
        projects=(
            await project_repo.list_active(callback.from_user.id)
            if projects_enabled and project_repo is not None else None
        ),
        group_index=group_index,
        show_help=show_help,
    )
    await _safe_rich_edit_message(
        rich_messages,
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        blocks=blocks,
        keyboard=keyboard,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("plan_project:"))
async def on_plan_project(
    callback: CallbackQuery,
    plan_draft_repo: PlanDraftRepo,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        _, draft_id_raw, group_index_raw, show_help_raw = callback.data.split(":", 3)
        draft_id = int(draft_id_raw)
        group_index = int(group_index_raw)
        show_help = bool(int(show_help_raw))
    except ValueError:
        await callback.answer()
        return

    draft = await plan_draft_repo.get_by_id(callback.from_user.id, draft_id)
    if draft is None or draft.status != "awaiting_input":
        await callback.answer(messages.Plan.DRAFT_STALE, show_alert=True)
        return

    tasks = await task_repo.list_active(callback.from_user.id)
    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    blocks, keyboard = _render_plan_prompt(
        tasks,
        draft,
        projects_enabled=projects_enabled,
        projects=(
            await project_repo.list_active(callback.from_user.id)
            if projects_enabled and project_repo is not None else None
        ),
        group_index=group_index,
        show_help=show_help,
    )
    await _safe_rich_edit_message(
        rich_messages,
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        blocks=blocks,
        keyboard=keyboard,
    )
    await callback.answer()


# ─── Ввод и редактирование черновика ─────────────────────────────────────────


async def _submit_plan_text(
    message: Message,
    draft_use_case: PlanDraftUseCase,
    plan_draft_repo: PlanDraftRepo,
    plan_date: date,
    rich_messages: RichMessageClient,
) -> None:
    if not message.text or not message.from_user:
        return
    try:
        draft = await draft_use_case.submit(
            user_id=message.from_user.id,
            plan_date=plan_date,
            chat_id=message.chat.id,
            source_message_id=message.message_id,
            raw_plan=message.text,
        )
    except BotDomainError as exc:
        await message.answer(str(exc))
        return

    preview_message_id = await rich_messages.send(
        chat_id=message.chat.id,
        blocks=render_plan_review(draft),
        reply_markup=_reply_markup(_review_keyboard(draft)),
        reply_to_message_id=message.message_id,
    )
    if draft.id is not None:
        await plan_draft_repo.set_preview_message_id(
            message.from_user.id, draft.id, preview_message_id
        )


@router.message(PlanStates.waiting_plan_text)
async def on_plan_text(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    rich_messages: RichMessageClient,
) -> None:
    await _submit_plan_text(
        message,
        _make_draft_use_case(
            plan_draft_repo,
            day_plan_repo,
            task_repo,
            plan_processor,
            profile_repo,
        ),
        plan_draft_repo,
        await _planned_date_from_state(state),
        rich_messages,
    )
    await state.clear()


@router.message(WaitingPlanDraftFilter())
async def on_recovered_plan_text(
    message: Message,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not message.from_user:
        return
    draft = await plan_draft_repo.get_waiting_input(
        message.from_user.id, message.chat.id
    )
    if draft is None:
        return
    await _submit_plan_text(
        message,
        _make_draft_use_case(
            plan_draft_repo,
            day_plan_repo,
            task_repo,
            plan_processor,
            profile_repo,
        ),
        plan_draft_repo,
        draft.plan_date,
        rich_messages,
    )


@router.edited_message()
async def on_plan_edited(
    message: Message,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not message.text or not message.from_user:
        return
    draft = await _make_draft_use_case(
        plan_draft_repo,
        day_plan_repo,
        task_repo,
        plan_processor,
        profile_repo,
    ).refresh_from_edit(
        message.from_user.id, message.chat.id, message.message_id, message.text
    )
    if draft is None or draft.preview_message_id is None:
        return
    await _safe_rich_edit_message(
        rich_messages,
        chat_id=message.chat.id,
        message_id=draft.preview_message_id,
        blocks=render_plan_review(draft),
        keyboard=_review_keyboard(draft),
    )


# ─── Подтверждение или отмена ─────────────────────────────────────────────────


@router.callback_query(F.data.startswith("plan_cancel:"))
async def on_plan_cancel(
    callback: CallbackQuery,
    plan_draft_repo: PlanDraftRepo,
    day_plan_repo: DayPlanRepo,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
) -> None:
    if not callback.data:
        await callback.answer()
        return
    try:
        draft_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    await _make_draft_use_case(
        plan_draft_repo,
        day_plan_repo,
        task_repo,
        plan_processor,
        profile_repo,
    ).cancel(callback.from_user.id, draft_id)
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            logger.debug("Plan review message was not deleted")
    await callback.answer()


# ─── Команда /day ────────────────────────────────────────────────────────────


@router.message(Command("day"))
async def cmd_day(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    user_repo: UserRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    habit_repo: HabitRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not message.from_user:
        return
    user_id = message.from_user.id
    await user_repo.get_or_create(user_id, message.from_user.username)
    profile = await profile_repo.get_or_create(user_id)
    zone_name = profile.timezone
    try:
        day = datetime.now(ZoneInfo(zone_name)).date() if isinstance(zone_name, str) else date.today()
    except (ValueError, ZoneInfoNotFoundError):
        day = date.today()
    plan = await day_plan_repo.get_plan_for_date(user_id, day)
    if plan is None:
        scheduled = [task for task in await task_repo.list_active(user_id) if task.due_date == day]
        if scheduled:
            lines = [f"• {escape(task.title[:200])}" for task in scheduled[:15]]
            await message.answer("\n".join(["<b>План на сегодня</b>", *lines]))
        await rich_messages.send(
            chat_id=message.chat.id,
            blocks=render_empty_day_prompt(),
            reply_markup=_reply_markup(
                _single_button(messages.Plan.BUTTON_CREATE_TODAY, "day_create")
            ),
        )
        return

    habits = await _active_habits(profile_repo, habit_repo, user_id, plan.plan_date)
    presentation = render_plan_presentation(plan, habits)
    await rich_messages.send(
        chat_id=message.chat.id,
        blocks=presentation.blocks,
        reply_markup=_reply_markup(
            _build_done_keyboard(plan, visible_item_ids=presentation.visible_item_ids)
        ),
    )


@router.callback_query(F.data == "day_create")
async def on_day_create(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    plan_draft_repo: PlanDraftRepo,
    rich_messages: RichMessageClient,
    project_repo: ProjectRepo | None = None,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    draft, blocks, keyboard = await _start_planning(
        user_id=callback.from_user.id,
        chat_id=callback.message.chat.id,
        plan_date=date.today(),
        state=state,
        task_repo=task_repo,
        project_repo=project_repo,
        profile_repo=profile_repo,
        draft_use_case=_make_draft_use_case(
            plan_draft_repo,
            day_plan_repo,
            task_repo,
            plan_processor,
            profile_repo,
        ),
    )
    await _safe_rich_edit_message(
        rich_messages,
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        blocks=blocks,
        keyboard=keyboard,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("plan_confirm:"))
async def on_plan_confirm(
    callback: CallbackQuery,
    plan_draft_repo: PlanDraftRepo,
    day_plan_repo: DayPlanRepo,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    plan_processor: PlanProcessor,
    habit_repo: HabitRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        _, draft_id_raw, revision_raw = callback.data.split(":", 2)
        draft_id, revision = int(draft_id_raw), int(revision_raw)
    except ValueError:
        await callback.answer()
        return

    confirmed = await _make_draft_use_case(
        plan_draft_repo,
        day_plan_repo,
        task_repo,
        plan_processor,
        profile_repo,
    ).confirm(callback.from_user.id, draft_id, revision)
    if confirmed is None:
        await callback.answer(messages.Plan.DRAFT_STALE, show_alert=True)
        return

    _, plan = confirmed
    habits = await _active_habits(
        profile_repo, habit_repo, callback.from_user.id, plan.plan_date
    )
    presentation = render_plan_presentation(plan, habits)
    # The review is intentionally a reply to the user's draft. The published
    # plan is a new standalone message, so it must not inherit that reply.
    try:
        await callback.message.delete()
    except Exception:
        logger.debug("Plan review message was not deleted")
    message_id = await rich_messages.send(
        chat_id=callback.message.chat.id,
        blocks=presentation.blocks,
        reply_markup=_reply_markup(_build_done_keyboard(
            plan, visible_item_ids=presentation.visible_item_ids
        )),
    )
    if plan.id is not None:
        await day_plan_repo.update_message_id(plan.id, message_id)
    await callback.answer()


# ─── Отметка пункта ───────────────────────────────────────────────────────────


@router.callback_query(F.data.startswith("plan_done:"))
async def on_plan_done(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    day_plan_repo: DayPlanRepo,
    profile_repo: ProfileRepo,
    habit_repo: HabitRepo,
    rich_messages: RichMessageClient,
) -> None:
    if not callback.data:
        await callback.answer()
        return

    try:
        item_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer()
        return

    changed_item = await CompletePlanItemUseCase(day_plan_repo, task_repo).execute(
        user_id=callback.from_user.id, item_id=item_id
    )
    if changed_item is None:
        await callback.answer(messages.Plan.ITEM_NOT_FOUND, show_alert=True)
        return

    plan = await day_plan_repo.get_plan_by_item_id(callback.from_user.id, item_id)
    if plan and callback.message:
        habits = await _active_habits(
            profile_repo,
            habit_repo,
            callback.from_user.id,
            plan.plan_date,
        )
        presentation = render_plan_presentation(plan, habits)
        await _safe_rich_edit_message(
            rich_messages,
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            blocks=presentation.blocks,
            keyboard=_build_done_keyboard(
                plan, visible_item_ids=presentation.visible_item_ids
            ),
        )

    await callback.answer(
        messages.Plan.TOAST_MARKED
        if changed_item.is_completed
        else messages.Plan.TOAST_UNMARKED
    )


async def _active_habits(
    profile_repo: ProfileRepo,
    habit_repo: HabitRepo,
    user_id: int,
    plan_date: date,
) -> list[Habit]:
    if not await profile_repo.is_enabled(user_id, "habits"):
        return []
    habits = await habit_repo.list_active(user_id)
    if not habits:
        return []

    logs = await habit_repo.list_logs_between(user_id, plan_date, plan_date)
    completed_habit_ids = {log.habit_id for log in logs if log.status == "done"}
    return [
        replace(habit, is_completed=habit.id in completed_habit_ids) for habit in habits
    ]


async def _safe_rich_edit_message(
    rich_messages: RichMessageClient,
    *,
    chat_id: int,
    message_id: int,
    blocks: list[dict],
    keyboard: InlineKeyboardMarkup | None,
) -> None:
    try:
        await rich_messages.edit(
            chat_id=chat_id,
            message_id=message_id,
            blocks=blocks,
            reply_markup=_reply_markup(keyboard),
        )
    except Exception:
        logger.debug("Plan rich message was not modified")
