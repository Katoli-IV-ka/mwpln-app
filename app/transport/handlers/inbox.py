from __future__ import annotations

import html
from collections.abc import Callable
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app import messages
from app.application.use_cases.inbox_triage import InboxTriageUseCase
from app.domain.entities.inbox import InboxItem
from app.infrastructure.database.repositories.inbox_repo import InboxRepo
from app.infrastructure.database.repositories.note_repo import NoteRepo
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.reminder_repo import ReminderRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.sync.notion_sync import NotionSync
from app.infrastructure.sync.note_notion_sync import NoteNotionSync
from app.transport.fsm.inbox_states import InboxStates

router = Router()


def _triage_keyboard(item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅", callback_data=f"inbox:task:{item_id}"),
        InlineKeyboardButton(text="📝", callback_data=f"inbox:note:{item_id}"),
        InlineKeyboardButton(text="⏲️", callback_data=f"inbox:reminder:{item_id}"),
        InlineKeyboardButton(text="🗑️", callback_data=f"inbox:delete:{item_id}"),
        InlineKeyboardButton(text="↪️", callback_data=f"inbox:defer:{item_id}"),
        InlineKeyboardButton(text="⏹️", callback_data=f"inbox:finish:{item_id}"),
    ]])


def _confirm_keyboard(kind: str, item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Сохранить", callback_data=f"inbox:{kind}_save:{item_id}"),
        InlineKeyboardButton(text="Изменить", callback_data=f"inbox:{kind}_edit:{item_id}"),
        InlineKeyboardButton(text="Назад", callback_data=f"inbox:back:{item_id}"),
    ]])


def _undo_keyboard(item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="↩️", callback_data=f"inbox:undo:{item_id}"),
        InlineKeyboardButton(text="▶️", callback_data="inbox:next"),
    ]])


def _item_text(item: InboxItem) -> str:
    source = {
        "text": "Текст",
        "voice_transcript": "Голос → текст",
        "image": "Изображение",
    }[item.kind.value]
    content = html.escape(item.content or "Без подписи")
    stamp = item.created_at.strftime("%d.%m %H:%M") if item.created_at else ""
    return f"<b>{source}</b>{f' · {stamp}' if stamp else ''}\n\n{content}"


def _default_title(item: InboxItem) -> str:
    if item.content and item.content.strip():
        return item.content.strip().splitlines()[0][:120]
    return "Изображение без подписи"


def _use_case(
    task_repo: TaskRepo,
    note_repo: NoteRepo,
    reminder_repo: ReminderRepo,
    inbox_repo: InboxRepo,
    note_notion_config_repo: NoteNotionConfigRepo | None = None,
) -> InboxTriageUseCase:
    return InboxTriageUseCase(
        task_repo, note_repo, reminder_repo, inbox_repo, note_notion_config_repo
    )


async def _show_next(message: Message, inbox_repo: InboxRepo, user_id: int) -> None:
    item = await inbox_repo.next_for_triage(user_id)
    if item is None:
        await message.answer(messages.Inbox.EMPTY)
        return
    if item.kind.value == "image" and item.attachments:
        attachment = item.attachments[0]
        await message.answer_photo(
            BufferedInputFile(attachment.content_bytes, filename=attachment.filename),
            caption=_item_text(item),
            reply_markup=_triage_keyboard(item.id or 0),
        )
        return
    await message.answer(_item_text(item), reply_markup=_triage_keyboard(item.id or 0))


async def _replace_with_next(callback: CallbackQuery, inbox_repo: InboxRepo) -> None:
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await _show_next(callback.message, inbox_repo, callback.from_user.id)


async def _edit_control(
    message: Message, text: str, keyboard: InlineKeyboardMarkup
) -> None:
    if message.photo:
        await message.edit_caption(caption=text, reply_markup=keyboard)
    else:
        await message.edit_text(text, reply_markup=keyboard)


async def _enabled(profile_repo: ProfileRepo, user_id: int) -> bool:
    return await profile_repo.is_enabled(user_id, "inbox")


def parse_reminder_datetime(text: str, timezone_name: str) -> datetime | None:
    try:
        local = datetime.strptime(text.strip(), "%d.%m.%Y %H:%M")
        return local.replace(tzinfo=ZoneInfo(timezone_name)).astimezone(timezone.utc)
    except (ValueError, ZoneInfoNotFoundError):
        return None


@router.message(Command("inbox"))
async def cmd_inbox(message: Message, profile_repo: ProfileRepo, inbox_repo: InboxRepo) -> None:
    if not message.from_user:
        return
    if not await _enabled(profile_repo, message.from_user.id):
        await message.answer(messages.Inbox.DISABLED)
        return
    await _show_next(message, inbox_repo, message.from_user.id)


@router.callback_query(F.data == "inbox_open")
async def on_open(callback: CallbackQuery, profile_repo: ProfileRepo, inbox_repo: InboxRepo) -> None:
    if not callback.message or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer(messages.Inbox.DISABLED, show_alert=True)
        return
    await _show_next(callback.message, inbox_repo, callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:task:") | F.data.startswith("inbox:note:"))
async def on_select_destination(callback: CallbackQuery, inbox_repo: InboxRepo) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    _, action, raw_id = callback.data.split(":")
    try:
        item_id = int(raw_id)
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    item = await inbox_repo.get(callback.from_user.id, item_id)
    if item is None or item.status.value not in {"pending", "deferred"}:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    label = "задачу" if action == "task" else "заметку"
    await _edit_control(
        callback.message,
        f"Сохранить как {label}?\n\n{_item_text(item)}",
        _confirm_keyboard(action, item_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:back:"))
async def on_back(callback: CallbackQuery, inbox_repo: InboxRepo) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        item_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    item = await inbox_repo.get(callback.from_user.id, item_id)
    if item is None or item.status.value not in {"pending", "deferred"}:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    await _edit_control(callback.message, _item_text(item), _triage_keyboard(item_id))
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:task_save:") | F.data.startswith("inbox:note_save:"))
async def on_save_destination(
    callback: CallbackQuery,
    task_repo: TaskRepo,
    note_repo: NoteRepo,
    reminder_repo: ReminderRepo,
    inbox_repo: InboxRepo,
    notion_sync: NotionSync,
    note_notion_config_repo: NoteNotionConfigRepo,
    note_notion_sync: NoteNotionSync,
    after_commit: list[Callable[[], None]],
) -> None:
    if not callback.data:
        await callback.answer()
        return
    _, action, raw_id = callback.data.split(":")
    action = action.removesuffix("_save")
    try:
        item_id = int(raw_id)
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    item = await inbox_repo.get(callback.from_user.id, item_id)
    if item is None:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    title = _default_title(item)
    use_case = _use_case(
        task_repo, note_repo, reminder_repo, inbox_repo, note_notion_config_repo
    )
    if action == "task":
        result = await use_case.save_as_task(callback.from_user.id, item_id, title)
        if result is not None:
            notion_sync.schedule_sync(callback.from_user.id)
    else:
        result = await use_case.save_as_note(callback.from_user.id, item_id, title, item.content)
    if result is None:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    await _replace_with_next(callback, inbox_repo)
    if action == "note" and result.notion_dirty:
        after_commit.append(lambda: note_notion_sync.schedule_sync(callback.from_user.id))
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:task_edit:") | F.data.startswith("inbox:note_edit:"))
async def on_edit_destination(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    _, action, raw_id = callback.data.split(":")
    try:
        item_id = int(raw_id)
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    await state.set_state(
        InboxStates.waiting_task_text if action == "task_edit" else InboxStates.waiting_note_text
    )
    await state.update_data(inbox_item_id=item_id)
    await callback.message.answer("Отправьте новый текст:")
    await callback.answer()


@router.message(InboxStates.waiting_task_text)
async def on_task_text(
    message: Message, state: FSMContext, task_repo: TaskRepo, note_repo: NoteRepo,
    reminder_repo: ReminderRepo, inbox_repo: InboxRepo, notion_sync: NotionSync,
    note_notion_config_repo: NoteNotionConfigRepo,
) -> None:
    if not message.from_user or not message.text:
        return
    item_id = (await state.get_data()).get("inbox_item_id")
    if not isinstance(item_id, int):
        await state.clear()
        return
    task = await _use_case(
        task_repo, note_repo, reminder_repo, inbox_repo, note_notion_config_repo
    ).save_as_task(
        message.from_user.id, item_id, message.text
    )
    await state.clear()
    if task is None:
        await message.answer(messages.Inbox.STALE_ACTION)
        return
    notion_sync.schedule_sync(message.from_user.id)
    await message.answer("Задача сохранена.")
    await _show_next(message, inbox_repo, message.from_user.id)


@router.message(InboxStates.waiting_note_text)
async def on_note_text(
    message: Message, state: FSMContext, task_repo: TaskRepo, note_repo: NoteRepo,
    reminder_repo: ReminderRepo, inbox_repo: InboxRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    note_notion_sync: NoteNotionSync,
    after_commit: list[Callable[[], None]],
) -> None:
    if not message.from_user or not message.text:
        return
    item_id = (await state.get_data()).get("inbox_item_id")
    if not isinstance(item_id, int):
        await state.clear()
        return
    content = message.text.strip()
    note = await _use_case(
        task_repo, note_repo, reminder_repo, inbox_repo, note_notion_config_repo
    ).save_as_note(
        message.from_user.id, item_id, content.splitlines()[0][:120], content
    )
    await state.clear()
    if note is None:
        await message.answer(messages.Inbox.STALE_ACTION)
        return
    await message.answer("Заметка сохранена.")
    await _show_next(message, inbox_repo, message.from_user.id)
    if note.notion_dirty:
        after_commit.append(lambda: note_notion_sync.schedule_sync(message.from_user.id))


@router.callback_query(F.data.startswith("inbox:defer:") | F.data.startswith("inbox:delete:"))
async def on_defer_or_delete(
    callback: CallbackQuery, task_repo: TaskRepo, note_repo: NoteRepo,
    reminder_repo: ReminderRepo, inbox_repo: InboxRepo,
) -> None:
    if not callback.data:
        await callback.answer()
        return
    _, action, raw_id = callback.data.split(":")
    try:
        item_id = int(raw_id)
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    use_case = _use_case(task_repo, note_repo, reminder_repo, inbox_repo)
    if action == "defer":
        if await use_case.defer(callback.from_user.id, item_id) is None:
            await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
            return
        await _replace_with_next(callback, inbox_repo)
    else:
        deleted = await use_case.start_delete(callback.from_user.id, item_id, datetime.now(timezone.utc))
        if deleted is None or not callback.message:
            await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
            return
        await _edit_control(callback.message, "Удалено. Можно отменить в течение 30 секунд.", _undo_keyboard(item_id))
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:undo:"))
async def on_undo(callback: CallbackQuery, inbox_repo: InboxRepo) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        item_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    item = await inbox_repo.undo_delete(callback.from_user.id, item_id, datetime.now(timezone.utc))
    if item is None:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    await _edit_control(callback.message, _item_text(item), _triage_keyboard(item_id))
    await callback.answer()


@router.callback_query(F.data == "inbox:next")
async def on_next(callback: CallbackQuery, inbox_repo: InboxRepo) -> None:
    await _replace_with_next(callback, inbox_repo)
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:finish:"))
async def on_finish(callback: CallbackQuery) -> None:
    if callback.message:
        await _edit_control(callback.message, "Разбор завершён.", InlineKeyboardMarkup(inline_keyboard=[]))
    await callback.answer()


@router.callback_query(F.data.startswith("inbox:reminder:"))
async def on_reminder(
    callback: CallbackQuery, state: FSMContext, inbox_repo: InboxRepo
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        item_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    item = await inbox_repo.get(callback.from_user.id, item_id)
    if item is None or item.status.value not in {"pending", "deferred"}:
        await callback.answer(messages.Inbox.STALE_ACTION, show_alert=True)
        return
    await state.set_state(InboxStates.waiting_reminder_datetime)
    await state.update_data(inbox_item_id=item_id, reminder_content=_default_title(item))
    await callback.message.answer("Когда напомнить? Формат: ДД.ММ.ГГГГ ЧЧ:ММ")
    await callback.answer()


@router.message(InboxStates.waiting_reminder_datetime)
async def on_reminder_datetime(
    message: Message,
    state: FSMContext,
    profile_repo: ProfileRepo,
    task_repo: TaskRepo,
    note_repo: NoteRepo,
    reminder_repo: ReminderRepo,
    inbox_repo: InboxRepo,
) -> None:
    if not message.from_user or not message.text:
        return
    data = await state.get_data()
    item_id = data.get("inbox_item_id")
    content = data.get("reminder_content")
    profile = await profile_repo.get_or_create(message.from_user.id)
    scheduled_at = parse_reminder_datetime(message.text, profile.timezone)
    if not isinstance(item_id, int) or not isinstance(content, str) or scheduled_at is None:
        await message.answer("Введите дату и время в формате ДД.ММ.ГГГГ ЧЧ:ММ.")
        return
    if scheduled_at <= datetime.now(timezone.utc):
        await message.answer("Укажите время в будущем.")
        return
    reminder = await _use_case(task_repo, note_repo, reminder_repo, inbox_repo).save_as_reminder(
        message.from_user.id, item_id, content, scheduled_at
    )
    await state.clear()
    if reminder is None:
        await message.answer(messages.Inbox.STALE_ACTION)
        return
    await message.answer("Напоминание сохранено.")
    await _show_next(message, inbox_repo, message.from_user.id)
