from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
import emoji

from app.domain.exceptions import ProjectNameConflict
from app.application.use_cases.project_mapping import ProjectMappingUseCase
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.sync.notion_sync import NotionSync
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.project_fetcher import ProjectPageFetcher
from app.messages import Projects, Settings
from app.transport.fsm.project_states import ProjectEditStates
from app.transport.input_lifecycle import (
    INPUT_ORIGIN_CHAT_ID,
    INPUT_ORIGIN_MESSAGE_ID,
    begin_input,
    finish_input,
)
from app.transport.settings_navigation import rows_of, with_parent_back

router = Router()


def _list_keyboard(items, has_archived: bool) -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(
        text=f"{item.emoji + ' ' if item.emoji else ''}{item.name}",
        callback_data=f"projects_open:{item.id}",
    ) for item in items if item.id is not None]
    rows = rows_of(buttons, 3)
    actions = [InlineKeyboardButton(text=Projects.BUTTON_ADD, callback_data="projects_add")]
    if has_archived:
        actions.append(InlineKeyboardButton(
            text=Projects.BUTTON_ARCHIVE_LIST, callback_data="projects_archive_list"
        ))
    rows.append(actions)
    return with_parent_back(rows, "profile_feature:projects")


def _card_keyboard(project_id: int, archived: bool) -> InlineKeyboardMarkup:
    action = "projects_restore" if archived else "projects_archive"
    action_text = Projects.BUTTON_RESTORE if archived else Projects.BUTTON_ARCHIVE
    rows = [
        [
            InlineKeyboardButton(text=Projects.BUTTON_MAPPING, callback_data=f"projects_mapping:{project_id}"),
            InlineKeyboardButton(text=Projects.BUTTON_EMOJI, callback_data=f"projects_emoji:{project_id}"),
        ],
        [
            InlineKeyboardButton(text=Projects.BUTTON_RENAME, callback_data=f"projects_rename:{project_id}"),
            InlineKeyboardButton(text=action_text, callback_data=f"{action}:{project_id}"),
        ],
        [InlineKeyboardButton(text=Projects.BUTTON_DELETE, callback_data=f"projects_delete:{project_id}")],
    ]
    return with_parent_back(rows, "projects_open")


def _clean_name(value: str) -> str | None:
    name = " ".join(value.split())
    return name if 1 <= len(name) <= 120 else None


def _clean_single_emoji(value: str) -> str | None:
    candidate = value.strip()
    return candidate if emoji.is_emoji(candidate) and emoji.emoji_count(candidate) == 1 else None


def _mapping_use_case(
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo,
    config_repo: ConfigRepo,
    project_page_fetcher: ProjectPageFetcher,
) -> ProjectMappingUseCase:
    return ProjectMappingUseCase(
        project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
    )


def _mapping_keyboard(config_id: int, project_id: int, pages: list) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=page.title,
            callback_data=f"projects_map:{config_id}:{project_id}:{page.id}",
        )]
        for page in pages
    ]
    rows.append([InlineKeyboardButton(
        text="Не сопоставлять", callback_data=f"projects_map:{config_id}:{project_id}:none"
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _enabled(repo: ProfileRepo, user_id: int) -> bool:
    return await repo.is_enabled(user_id, "projects")


async def _show_list(message: Message, repo: ProjectRepo, user_id: int) -> None:
    items = await repo.list_active(user_id)
    archived = await repo.list_archived(user_id)
    text = Settings.page("Проекты", body="" if items else Projects.EMPTY)
    await message.edit_text(text, reply_markup=_list_keyboard(items, bool(archived)))


async def _show_card(message: Message, project_id: int, project) -> None:
    suffix = "\n\n<i>В архиве</i>" if project.is_archived else ""
    await message.edit_text(
        Settings.page(
            "Проекты", project.name,
            body=f"{project.emoji + ' ' if project.emoji else ''}{project.name}{suffix}",
        ),
        reply_markup=_card_keyboard(project_id, project.is_archived),
    )


@router.callback_query(F.data == "projects_open")
async def on_open(callback: CallbackQuery, profile_repo: ProfileRepo, project_repo: ProjectRepo) -> None:
    if not callback.message:
        return
    if not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Сначала включите Проекты в /settings.", show_alert=True)
        return
    await _show_list(callback.message, project_repo, callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data.startswith("projects_open:"))
async def on_card(callback: CallbackQuery, profile_repo: ProfileRepo, project_repo: ProjectRepo) -> None:
    if not callback.message or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        project_id = int((callback.data or "").split(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    project = await project_repo.get_active(callback.from_user.id, project_id)
    if project is None:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await _show_card(callback.message, project_id, project)
    await callback.answer()


@router.callback_query(F.data == "projects_archive_list")
async def on_archive_list(
    callback: CallbackQuery, profile_repo: ProfileRepo, project_repo: ProjectRepo
) -> None:
    if not callback.message or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    items = await project_repo.list_archived(callback.from_user.id)
    rows = [
        [InlineKeyboardButton(text=item.name, callback_data=f"projects_open_archived:{item.id}")]
        for item in items if item.id is not None
    ]
    text = Settings.page("Проекты", "Архив", body="" if items else Projects.ARCHIVE_EMPTY)
    await callback.message.edit_text(
        text, reply_markup=with_parent_back(rows, "projects_open")
    )
    await callback.answer()


@router.callback_query(F.data.startswith("projects_open_archived:"))
async def on_archived_card(
    callback: CallbackQuery, profile_repo: ProfileRepo, project_repo: ProjectRepo
) -> None:
    if not callback.message or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        project_id = int((callback.data or "").rsplit(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    project = await project_repo.get(callback.from_user.id, project_id)
    if project is None or not project.is_archived:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await _show_card(callback.message, project_id, project)
    await callback.answer()


@router.callback_query(F.data.startswith("projects_mapping:"))
async def on_mapping_open(
    callback: CallbackQuery,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo,
    config_repo: ConfigRepo,
    token_repo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    project_page_fetcher: ProjectPageFetcher,
) -> None:
    if not callback.message or not callback.data or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        project_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    config = await config_repo.get_active_config(callback.from_user.id)
    if config is None:
        await callback.answer("Сначала подключите Notion в /settings.", show_alert=True)
        return
    encrypted = await token_repo.get_token(callback.from_user.id)
    if not encrypted:
        await callback.answer("Notion-токен не найден.", show_alert=True)
        return
    use_case = _mapping_use_case(
        project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
    )
    client = notion_factory.create(encryption.decrypt(encrypted))
    try:
        preparation = await use_case.prepare(callback.from_user.id, config.id, client)
    finally:
        await client.aclose()
    project = next((item for item in preparation.projects if item.id == project_id), None)
    if project is None:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await callback.message.edit_text(
        f"Сопоставьте проект <b>{project.name}</b> со страницей Notion:",
        reply_markup=_mapping_keyboard(config.id, project_id, preparation.pages),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("projects_map:"))
async def on_mapping_choice(
    callback: CallbackQuery,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo,
    config_repo: ConfigRepo,
    token_repo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    project_page_fetcher: ProjectPageFetcher,
    notion_sync: NotionSync,
) -> None:
    if not callback.message or not callback.data or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        _, config_raw, project_raw, page_raw = callback.data.split(":", 3)
        config_id, project_id = int(config_raw), int(project_raw)
    except ValueError:
        await callback.answer()
        return
    encrypted = await token_repo.get_token(callback.from_user.id)
    if not encrypted:
        await callback.answer("Notion-токен не найден.", show_alert=True)
        return
    use_case = _mapping_use_case(
        project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
    )
    client = notion_factory.create(encryption.decrypt(encrypted))
    try:
        preparation = await use_case.prepare(callback.from_user.id, config_id, client)
    finally:
        await client.aclose()
    try:
        await use_case.save_choice(
            callback.from_user.id,
            config_id,
            project_id,
            None if page_raw == "none" else page_raw,
            {page.id for page in preparation.pages},
        )
    except Exception:
        await callback.answer("Не удалось сохранить мапинг.", show_alert=True)
        return
    count = await use_case.preview_apply(callback.from_user.id, {project_id})
    await callback.message.edit_text(
        Projects.mapping_apply_question(count),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Применить", callback_data=f"projects_map_apply:{project_id}:yes"),
            InlineKeyboardButton(text="Не применять", callback_data=f"projects_map_apply:{project_id}:no"),
        ]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("projects_map_apply:"))
async def on_mapping_apply(
    callback: CallbackQuery,
    profile_repo: ProfileRepo,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo,
    config_repo: ConfigRepo,
    project_page_fetcher: ProjectPageFetcher,
    notion_sync: NotionSync,
) -> None:
    if not callback.message or not callback.data or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        _, project_raw, decision = callback.data.rsplit(":", 2)
        project_id = int(project_raw)
    except ValueError:
        await callback.answer()
        return
    if decision == "yes":
        use_case = _mapping_use_case(
            project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
        )
        changed = await use_case.apply(callback.from_user.id, {project_id})
        if changed:
            notion_sync.schedule_sync(callback.from_user.id)
    project = await project_repo.get(callback.from_user.id, project_id)
    if project is None:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await _show_card(callback.message, project_id, project)
    await callback.answer("Мапинг сохранён")


@router.callback_query(F.data == "projects_add")
async def on_add(callback: CallbackQuery, state: FSMContext, profile_repo: ProfileRepo) -> None:
    if not callback.message:
        return
    if not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    await begin_input(
        callback.message, state, ProjectEditStates.waiting_new_name, Projects.ASK_NAME
    )
    await callback.answer()


@router.message(ProjectEditStates.waiting_new_name)
async def on_add_name(
    message: Message, state: FSMContext, project_repo: ProjectRepo, profile_repo: ProfileRepo,
    notion_sync: NotionSync,
) -> None:
    if not message.from_user or not message.text:
        return
    if not await _enabled(profile_repo, message.from_user.id):
        await state.clear()
        await message.answer("Проекты выключены. Включите их в /settings.")
        return
    name = _clean_name(message.text)
    if name is None:
        await message.answer("Введите название от 1 до 120 символов.")
        return
    try:
        await project_repo.create(message.from_user.id, name)
    except ProjectNameConflict:
        await message.answer("Проект с таким названием уже есть.")
        return
    notion_sync.schedule_sync(message.from_user.id)
    data = await finish_input(message.bot, state)
    try:
        await message.bot.edit_message_text(
            chat_id=data[INPUT_ORIGIN_CHAT_ID], message_id=data[INPUT_ORIGIN_MESSAGE_ID],
            text=Settings.page("Проекты", body="Проект добавлен."), reply_markup=_list_keyboard(
                await project_repo.list_active(message.from_user.id),
                bool(await project_repo.list_archived(message.from_user.id)),
            ),
        )
    except (KeyError, AttributeError):
        await message.answer("Проект добавлен.")


@router.callback_query(F.data.startswith("projects_rename:"))
async def on_rename(
    callback: CallbackQuery, state: FSMContext, profile_repo: ProfileRepo, project_repo: ProjectRepo
) -> None:
    if not callback.message or not callback.data or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        project_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    if await project_repo.get(callback.from_user.id, project_id) is None:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await begin_input(
        callback.message,
        state,
        ProjectEditStates.waiting_rename,
        Projects.ASK_RENAME,
        project_id=project_id,
    )
    await callback.answer()


@router.message(ProjectEditStates.waiting_rename)
async def on_rename_name(
    message: Message, state: FSMContext, project_repo: ProjectRepo, profile_repo: ProfileRepo
) -> None:
    if not message.from_user or not message.text:
        return
    if not await _enabled(profile_repo, message.from_user.id):
        await state.clear()
        await message.answer("Проекты выключены. Включите их в /settings.")
        return
    name = _clean_name(message.text)
    if name is None:
        await message.answer("Введите название от 1 до 120 символов.")
        return
    data = await state.get_data()
    try:
        project_id = int(data["project_id"])
    except (KeyError, TypeError, ValueError):
        await finish_input(message.bot, state)
        return
    try:
        project = await project_repo.rename(message.from_user.id, project_id, name)
    except ProjectNameConflict:
        await message.answer("Проект с таким названием уже есть.")
        return
    if project is None:
        await message.answer("Проект недоступен.")
        return
    data = await finish_input(message.bot, state)
    try:
        await _show_card(
            _StoredMessage(
                message.bot, data[INPUT_ORIGIN_CHAT_ID], data[INPUT_ORIGIN_MESSAGE_ID]
            ), project_id, project
        )
    except (KeyError, AttributeError):
        await message.answer("Название проекта изменено.")


@router.callback_query(F.data.startswith("projects_emoji:"))
async def on_emoji(
    callback: CallbackQuery, state: FSMContext, profile_repo: ProfileRepo, project_repo: ProjectRepo
) -> None:
    if not callback.message or not callback.data or not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        project_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    if await project_repo.get(callback.from_user.id, project_id) is None:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await begin_input(
        callback.message,
        state,
        ProjectEditStates.waiting_emoji,
        Projects.ASK_EMOJI,
        project_id=project_id,
    )
    await callback.answer()


@router.message(ProjectEditStates.waiting_emoji)
async def on_emoji_value(
    message: Message, state: FSMContext, project_repo: ProjectRepo, profile_repo: ProfileRepo
) -> None:
    if not message.from_user or not message.text:
        return
    if not await _enabled(profile_repo, message.from_user.id):
        await finish_input(message.bot, state)
        await message.answer("Проекты выключены. Включите их в /settings.")
        return
    value = _clean_single_emoji(message.text)
    if value is None:
        await message.answer("Отправьте ровно один emoji.")
        return
    data = await state.get_data()
    try:
        project_id = int(data["project_id"])
    except (KeyError, TypeError, ValueError):
        await state.clear()
        return
    project = await project_repo.set_emoji(message.from_user.id, project_id, value)
    if project is None:
        await message.answer("Проект недоступен.")
        return
    data = await finish_input(message.bot, state)
    try:
        await _show_card(
            _StoredMessage(
                message.bot, data[INPUT_ORIGIN_CHAT_ID], data[INPUT_ORIGIN_MESSAGE_ID]
            ), project_id, project
        )
    except (KeyError, AttributeError):
        await message.answer("Emoji проекта сохранён.")


class _StoredMessage:
    def __init__(self, bot, chat_id: int, message_id: int) -> None:
        self.bot = bot
        self.chat = type("Chat", (), {"id": chat_id})()
        self.message_id = message_id

    async def edit_text(self, text: str, reply_markup: InlineKeyboardMarkup) -> None:
        await self.bot.edit_message_text(
            chat_id=self.chat.id, message_id=self.message_id,
            text=text, reply_markup=reply_markup,
        )


@router.callback_query(F.data.startswith("projects_archive:") | F.data.startswith("projects_restore:"))
async def on_archive(
    callback: CallbackQuery, project_repo: ProjectRepo, profile_repo: ProfileRepo
) -> None:
    if not callback.data or not callback.message:
        return
    if not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    action, raw_id = callback.data.split(":", 1)
    try:
        project_id = int(raw_id)
    except ValueError:
        await callback.answer()
        return
    changed = await (project_repo.restore(callback.from_user.id, project_id) if action == "projects_restore" else project_repo.archive(callback.from_user.id, project_id))
    if not changed:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    await _show_list(callback.message, project_repo, callback.from_user.id)
    await callback.answer("Восстановлено" if action == "projects_restore" else "Архивировано")


@router.callback_query(F.data.startswith("projects_delete:"))
async def on_delete(callback: CallbackQuery, profile_repo: ProfileRepo) -> None:
    if not callback.message or not callback.data:
        return
    if not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    raw_id = callback.data.split(":", 1)[1]
    await callback.message.edit_text("Удалить проект и снять его со всех задач?", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=Projects.BUTTON_CONFIRM_DELETE, callback_data=f"projects_delete_confirm:{raw_id}")],
        [InlineKeyboardButton(text=Projects.BUTTON_BACK, callback_data=f"projects_open:{raw_id}")],
    ]))
    await callback.answer()


@router.callback_query(F.data.startswith("projects_delete_confirm:"))
async def on_delete_confirm(
    callback: CallbackQuery, project_repo: ProjectRepo, profile_repo: ProfileRepo, notion_sync: NotionSync
) -> None:
    if not callback.message or not callback.data:
        return
    if not await _enabled(profile_repo, callback.from_user.id):
        await callback.answer("Проекты выключены.", show_alert=True)
        return
    try:
        project_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer()
        return
    count = await project_repo.delete_with_tasks(callback.from_user.id, project_id)
    if count is None:
        await callback.answer("Проект недоступен.", show_alert=True)
        return
    if count:
        notion_sync.schedule_sync(callback.from_user.id)
    await _show_list(callback.message, project_repo, callback.from_user.id)
    await callback.answer(Projects.deleted(count))
