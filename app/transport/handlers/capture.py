from __future__ import annotations

import html
from io import BytesIO
import logging

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import default_state
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
)

from app import messages
from app.domain.entities.task import Task
from app.domain.entities.inbox import InboxKind
from app.infrastructure.database.repositories.inbox_repo import InboxRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.llm.task_analyzer import TaskAnalyzer
from app.infrastructure.llm.voice_transcriber import VoiceTranscriber
from app.infrastructure.sync.notion_sync import NotionSync
from app.infrastructure.telegram.rich_messages import RichMessageClient
from app.transport.fsm.capture_states import CaptureStates
from app.transport.handlers.tasks import build_task_card
from app.transport.input_lifecycle import begin_input, finish_input

logger = logging.getLogger(__name__)
router = Router()


def _preview_keyboard(needs_clarification: bool) -> InlineKeyboardMarkup:
    if not needs_clarification:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=messages.Capture.BUTTON_ADD, callback_data="cap_add"
                    ),
                    InlineKeyboardButton(
                        text=messages.Capture.BUTTON_CANCEL,
                        callback_data="cap_cancel",
                    ),
                ]
            ]
        )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=messages.Capture.BUTTON_ADD_AS_IS, callback_data="cap_add"
                ),
                InlineKeyboardButton(
                    text=messages.Capture.BUTTON_CLARIFY, callback_data="cap_clarify"
                ),
                InlineKeyboardButton(
                    text=messages.Capture.BUTTON_CANCEL, callback_data="cap_cancel"
                ),
            ]
        ]
    )


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=messages.Capture.BUTTON_ADD, callback_data="cap_confirm"
                ),
                InlineKeyboardButton(
                    text=messages.Capture.BUTTON_CANCEL, callback_data="cap_cancel"
                ),
            ]
        ]
    )


# ─── Голосовое сообщение → предпросмотр ───────────────────────────────────────

@router.message(
    F.voice,
    StateFilter(default_state, CaptureStates.preview, CaptureStates.confirming),
)
async def on_voice_message(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    user_repo: UserRepo,
    task_analyzer: TaskAnalyzer,
    profile_repo: ProfileRepo,
    voice_transcriber: VoiceTranscriber,
    project_repo: ProjectRepo,
    inbox_repo: InboxRepo,
) -> None:
    if not message.voice or not message.from_user:
        return

    try:
        telegram_file = await message.bot.get_file(message.voice.file_id)
        buffer = BytesIO()
        await message.bot.download(telegram_file, destination=buffer)
        text = await voice_transcriber.transcribe(
            buffer.getvalue(), message.voice.mime_type or "audio/ogg"
        )
    except Exception:
        logger.exception("Voice transcription failed")
        await message.answer(messages.Capture.VOICE_RETRY)
        return

    if not text:
        await message.answer(messages.Capture.VOICE_RETRY)
        return

    if await profile_repo.is_enabled(message.from_user.id, "inbox"):
        await user_repo.get_or_create(message.from_user.id, message.from_user.username)
        await inbox_repo.capture_text(message.from_user.id, text, InboxKind.VOICE_TRANSCRIPT)
        await message.answer(messages.Inbox.CAPTURED)
        return

    await _show_preview(
        message, state, task_repo, user_repo, task_analyzer, profile_repo, project_repo, text
    )


# ─── Свободное сообщение → предпросмотр ───────────────────────────────────────

@router.message(
    F.text,
    StateFilter(default_state, CaptureStates.preview, CaptureStates.confirming),
)
async def on_free_text(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    user_repo: UserRepo,
    task_analyzer: TaskAnalyzer,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
    inbox_repo: InboxRepo,
) -> None:
    if not message.text or not message.from_user or message.text.startswith("/"):
        return

    if await profile_repo.is_enabled(message.from_user.id, "inbox"):
        text = message.text.strip()
        if not text:
            return
        await user_repo.get_or_create(message.from_user.id, message.from_user.username)
        await inbox_repo.capture_text(message.from_user.id, text, InboxKind.TEXT)
        await message.answer(messages.Inbox.CAPTURED)
        return

    await _show_preview(
        message,
        state,
        task_repo,
        user_repo,
        task_analyzer,
        profile_repo,
        project_repo,
        message.text.strip(),
    )


@router.message(F.photo, StateFilter(default_state))
async def on_photo_message(
    message: Message,
    user_repo: UserRepo,
    profile_repo: ProfileRepo,
    inbox_repo: InboxRepo,
) -> None:
    if not message.from_user or not message.photo:
        return
    if not await profile_repo.is_enabled(message.from_user.id, "inbox"):
        return

    try:
        photo = message.photo[-1]
        telegram_file = await message.bot.get_file(photo.file_id)
        buffer = BytesIO()
        await message.bot.download(telegram_file, destination=buffer)
        await user_repo.get_or_create(message.from_user.id, message.from_user.username)
        await inbox_repo.capture_image(
            message.from_user.id,
            message.caption.strip() if message.caption else None,
            f"telegram-photo-{photo.file_unique_id}.jpg",
            "image/jpeg",
            buffer.getvalue(),
        )
    except Exception:
        logger.exception("Inbox image capture failed")
        await message.answer(messages.Inbox.IMAGE_RETRY)
        return
    await message.answer(messages.Inbox.CAPTURED)


async def _show_preview(
    message: Message,
    state: FSMContext,
    task_repo: TaskRepo,
    user_repo: UserRepo,
    task_analyzer: TaskAnalyzer,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
    text: str,
) -> None:
    # Если предыдущий предпросмотр ещё висит — он относится к другому
    # черновику, снимаем его, чтобы кнопки не сработали не туда.
    await _drop_pending_preview(message, state)

    await user_repo.get_or_create(message.from_user.id, message.from_user.username)
    if await profile_repo.is_enabled(message.from_user.id, "ai"):
        projects = await project_repo.list_active(message.from_user.id)
        analysis = await task_analyzer.analyze(text, [project.name for project in projects])
    else:
        from app.infrastructure.llm.task_analyzer import TaskAnalysis
        analysis = TaskAnalysis(False, None, None, None)

    sent = await message.answer(
        messages.Capture.preview(
            text, analysis.detected_project, analysis.problem_description
        ),
        reply_markup=_preview_keyboard(analysis.needs_clarification),
        reply_parameters=ReplyParameters(message_id=message.message_id),
    )

    await state.set_state(CaptureStates.preview)
    await state.update_data(
        draft_text=text,
        project=analysis.detected_project,
        question=analysis.question,
        preview_chat_id=sent.chat.id,
        preview_message_id=sent.message_id,
    )


# ─── Добавить (как есть) ──────────────────────────────────────────────────────

@router.callback_query(F.data == "cap_add")
async def on_capture_add(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    rich_messages: RichMessageClient,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
) -> None:
    data = await state.get_data()
    text = data.get("draft_text")
    if not text:
        await state.clear()
        await callback.answer()
        return

    task = await _create_task(
        task_repo, project_repo, callback.from_user.id, text, data.get("project")
    )
    notion_sync.schedule_sync(callback.from_user.id)
    await state.clear()
    await _show_created_task_card(
        callback, rich_messages, task, task_repo, profile_repo, project_repo
    )
    await callback.answer()


# ─── Уточнить ─────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "cap_clarify")
async def on_capture_clarify(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    question = data.get("question")
    if not question:
        await callback.answer()
        return

    if callback.message:
        await begin_input(
            callback.message,
            state,
            CaptureStates.waiting_clarification,
            messages.Capture.question(question),
        )
    await callback.answer()


@router.message(CaptureStates.waiting_clarification)
async def on_clarification_answer(
    message: Message, state: FSMContext, task_analyzer: TaskAnalyzer
) -> None:
    if not message.text or not message.from_user:
        return

    data = await finish_input(message.bot, state)

    new_title = await task_analyzer.reformulate(
        original=data.get("draft_text", ""),
        question=data.get("question") or "",
        answer=message.text.strip(),
    )

    await state.set_state(CaptureStates.confirming)
    await state.update_data(**data, draft_text=new_title)
    await _edit_by_id(
        message, data, messages.Capture.confirm(new_title), _confirm_keyboard()
    )


# ─── Финальное подтверждение ──────────────────────────────────────────────────

@router.callback_query(F.data == "cap_confirm")
async def on_capture_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    rich_messages: RichMessageClient,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
) -> None:
    data = await state.get_data()
    title = data.get("draft_text")
    if not title:
        await state.clear()
        await callback.answer()
        return

    task = await _create_task(
        task_repo, project_repo, callback.from_user.id, title, data.get("project")
    )
    notion_sync.schedule_sync(callback.from_user.id)
    await state.clear()
    await _show_created_task_card(
        callback, rich_messages, task, task_repo, profile_repo, project_repo
    )
    await callback.answer()


# ─── Отмена ───────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "cap_cancel")
async def on_capture_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _edit(callback, messages.Capture.CANCELLED)
    await callback.answer()


# ─── Вспомогательное ──────────────────────────────────────────────────────────

async def _create_task(
    task_repo: TaskRepo,
    project_repo: ProjectRepo,
    user_id: int,
    title: str,
    project: str | None,
) -> Task:
    local_project = (
        await project_repo.find_active_by_name(user_id, project) if project else None
    )
    return await task_repo.create(
        Task(user_id=user_id, title=title, project_id=local_project.id if local_project else None)
    )


async def _drop_pending_preview(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    chat_id = data.get("preview_chat_id")
    message_id = data.get("preview_message_id")
    await state.clear()
    if not chat_id or not message_id:
        return
    try:
        await message.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        logger.debug("Stale capture preview was not deleted")


async def _edit(
    callback: CallbackQuery,
    text: str,
    keyboard: InlineKeyboardMarkup | None = None,
) -> None:
    if not callback.message:
        return
    try:
        await callback.message.edit_text(text, reply_markup=keyboard)
    except Exception:
        logger.debug("Capture message was not modified")


async def _edit_rich_confirmation(
    callback: CallbackQuery, rich_messages: RichMessageClient, title: str
) -> None:
    if not callback.message:
        return
    try:
        await rich_messages.edit(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            blocks=[
                {
                    "type": "paragraph",
                    # The copy helper escapes for regular HTML messages. Rich
                    # blocks are structured plain text, so unescape once to
                    # display the exact stored title without adding an HTML
                    # fallback.
                    "text": html.unescape(messages.Capture.added_with_title(title)),
                }
            ],
            reply_markup=None,
        )
    except Exception:
        logger.debug("Capture rich message was not modified")


async def _show_created_task_card(
    callback: CallbackQuery,
    rich_messages: RichMessageClient,
    task: Task,
    task_repo: TaskRepo,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
) -> None:
    if task.id is None:
        await _edit_rich_confirmation(callback, rich_messages, task.title)
        return

    try:
        rendered = await build_task_card(
            user_id=task.user_id,
            task_id=task.id,
            task_repo=task_repo,
            profile_repo=profile_repo,
            project_repo=project_repo,
            heading=f"〽️ {task.title}",
        )
    except Exception:
        logger.debug("Created task card could not be built")
        await _edit_rich_confirmation(callback, rich_messages, task.title)
        return

    if rendered is None or callback.message is None:
        await _edit_rich_confirmation(callback, rich_messages, task.title)
        return

    blocks, reply_markup = rendered
    try:
        await rich_messages.edit(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            blocks=blocks,
            reply_markup=reply_markup,
        )
    except Exception:
        logger.debug("Created task card was not modified")


async def _edit_by_id(
    message: Message,
    data: dict,
    text: str,
    keyboard: InlineKeyboardMarkup | None,
) -> None:
    chat_id = data.get("preview_chat_id")
    message_id = data.get("preview_message_id")
    if not chat_id or not message_id:
        await message.answer(text, reply_markup=keyboard)
        return
    try:
        await message.bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            reply_markup=keyboard,
        )
    except Exception:
        logger.debug("Capture message was not modified")


async def _delete_silently(message: Message) -> None:
    try:
        await message.delete()
    except Exception:
        logger.debug("Could not delete user message")
