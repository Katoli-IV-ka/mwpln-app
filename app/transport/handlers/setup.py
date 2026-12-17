from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.use_cases.set_token import SetTokenUseCase
from app.application.use_cases.notion_backfill import NotionBackfillUseCase
from app.application.use_cases.setup import (
    DATE_TYPES,
    DESCRIPTION_TYPES,
    PROJECT_TYPES,
    STATUS_TYPES,
    FinalizedSetup,
    SetupUseCase,
)
from app.application.use_cases.project_mapping import ProjectMappingUseCase
from app.domain.exceptions import (
    BotDomainError,
    InvalidNotionUrlError,
    NotionAuthError,
    SetupIncompleteError,
    TableNotSuitableError,
    TokenNotFoundError,
)
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.notion_import_repo import NotionImportRepo
from app.infrastructure.database.repositories.setup_session_repo import SetupSessionRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.schema_reader import FieldInfo, SchemaReader
from app.infrastructure.notion.project_fetcher import ProjectPageFetcher
from app.infrastructure.notion.task_creator import TaskCreator
from app.infrastructure.sync.notion_sync import NotionSync
from app.messages import NotionSetup, Projects
from app.transport.fsm.setup_states import SetupStates
from app.transport.handlers import profile as profile_handler

logger = logging.getLogger(__name__)
router = Router()


def _build_use_case(
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> SetupUseCase:
    return SetupUseCase(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )


def _build_token_use_case(
    user_repo: UserRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
) -> SetTokenUseCase:
    return SetTokenUseCase(user_repo, encryption, notion_factory)


def _build_backfill_use_case(
    db_session: AsyncSession,
    task_repo: TaskRepo,
    config_repo: ConfigRepo,
    token_repo: TokenRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
) -> NotionBackfillUseCase:
    return NotionBackfillUseCase(
        db_session,
        NotionImportRepo(db_session),
        task_repo,
        config_repo,
        token_repo,
        encryption,
        notion_factory,
        TaskCreator(),
        ProjectMappingRepo(db_session),
    )


def _build_project_mapping_use_case(
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo: TaskRepo,
    config_repo: ConfigRepo,
    project_page_fetcher: ProjectPageFetcher,
) -> ProjectMappingUseCase:
    return ProjectMappingUseCase(
        project_repo,
        project_mapping_repo,
        task_repo,
        config_repo,
        project_page_fetcher,
    )


def _cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=NotionSetup.BUTTON_CANCEL,
            callback_data=NotionSetup.CALLBACK_CANCEL,
        )
    ]])


def _backfill_keyboard(batch_id: int, *, retry: bool = False) -> InlineKeyboardMarkup:
    if retry:
        buttons = [
            InlineKeyboardButton(
                text=NotionSetup.BUTTON_BACKFILL_RETRY,
                callback_data=f"notion_backfill:{batch_id}:retry",
            )
        ]
    else:
        buttons = [
            InlineKeyboardButton(
                text=NotionSetup.BUTTON_BACKFILL_YES,
                callback_data=f"notion_backfill:{batch_id}:yes",
            ),
            InlineKeyboardButton(
                text=NotionSetup.BUTTON_BACKFILL_NO,
                callback_data=f"notion_backfill:{batch_id}:no",
            ),
        ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def _mapping_confirmation_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=NotionSetup.BUTTON_CONFIRM_MAPPING,
            callback_data=NotionSetup.CALLBACK_CONFIRM_MAPPING,
        )],
        [InlineKeyboardButton(
            text=NotionSetup.BUTTON_RESTART_MAPPING,
            callback_data=NotionSetup.CALLBACK_RESTART_MAPPING,
        )],
        [InlineKeyboardButton(
            text=NotionSetup.BUTTON_CANCEL,
            callback_data=NotionSetup.CALLBACK_CANCEL,
        )],
    ])


def _project_mapping_keyboard(
    config_id: int, project_id: int, pages: list[dict]
) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=page["title"],
            callback_data=f"setup_project_map:{config_id}:{project_id}:{page['id']}",
        )]
        for page in pages
    ]
    rows.insert(0, [InlineKeyboardButton(
        text="Остальные автоматически",
        callback_data=f"setup_project_map:{config_id}:{project_id}:auto",
    )])
    rows.append([InlineKeyboardButton(
        text="Не сопоставлять",
        callback_data=f"setup_project_map:{config_id}:{project_id}:none",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _project_mapping_apply_keyboard(config_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Применить", callback_data=f"setup_project_map_apply:{config_id}:yes"),
        InlineKeyboardButton(text="Не применять", callback_data=f"setup_project_map_apply:{config_id}:no"),
    ]])


async def _edit_control_message(
    bot: Bot,
    setup_session_repo: SetupSessionRepo,
    user_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    session = await setup_session_repo.get_or_create(user_id)
    data = session.data_json or {}
    await bot.edit_message_text(
        chat_id=data["control_chat_id"],
        message_id=data["control_message_id"],
        text=text,
        reply_markup=reply_markup,
    )


async def _restart_setup_with_error(
    callback: CallbackQuery, state: FSMContext, error_text: str
) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_text(error_text)
    await callback.answer(error_text, show_alert=True)


async def _notify_outdated_step(callback: CallbackQuery) -> None:
    text = "Шаг устарел. Используйте кнопки из последнего сообщения мастера."
    if callback.message:
        await callback.message.edit_text(text)
    await callback.answer(
        text, show_alert=True,
    )


def _fields_keyboard(fields: list, prefix: str, skip: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=f"{f.name} ({f.field_type})",
            callback_data=f"{prefix}:{index}",
        )]
        for index, f in enumerate(fields)
    ]
    if skip:
        buttons.append([InlineKeyboardButton(text="Пропустить", callback_data=f"{prefix}:__skip__")])
    buttons.append([InlineKeyboardButton(
        text=NotionSetup.BUTTON_CANCEL,
        callback_data=NotionSetup.CALLBACK_CANCEL,
    )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _project_field_label(field: FieldInfo) -> str:
    if field.field_type != "relation":
        return f"{field.name} ({field.field_type})"

    related_db_name = field.related_database_title
    if not related_db_name:
        if field.relation_database_id:
            related_db_name = f"База {field.relation_database_id.split('-', 1)[0]}"
        else:
            related_db_name = "База ?"

    return f"{related_db_name} ({field.name})"


def _project_fields_keyboard(
    fields: list[FieldInfo], prefix: str, skip: bool = False
) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=_project_field_label(f),
            callback_data=f"{prefix}:{index}",
        )]
        for index, f in enumerate(fields)
    ]
    if skip:
        buttons.append([InlineKeyboardButton(text="Пропустить", callback_data=f"{prefix}:__skip__")])
    buttons.append([InlineKeyboardButton(
        text=NotionSetup.BUTTON_CANCEL,
        callback_data=NotionSetup.CALLBACK_CANCEL,
    )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def _selected_field_name(
    setup_session_repo: SetupSessionRepo,
    user_id: int,
    raw_value: str,
    allowed_types: set[str],
    *,
    external_relation_only: bool = False,
) -> str | None:
    if raw_value == "__skip__":
        return None
    try:
        index = int(raw_value)
    except ValueError as exc:
        raise SetupIncompleteError() from exc
    session = await setup_session_repo.get_or_create(user_id)
    fields = [FieldInfo.from_dict(item) for item in (session.data_json or {}).get("fields", [])]
    candidates = [field for field in fields if field.field_type in allowed_types]
    if external_relation_only:
        candidates = [field for field in candidates if field.relation_is_external]
    if index < 0 or index >= len(candidates):
        raise SetupIncompleteError()
    return candidates[index].name


_MODES = {
    NotionSetup.CALLBACK_START: "initial_connect",
    NotionSetup.CALLBACK_REPLACE_TOKEN: "replace_token",
    NotionSetup.CALLBACK_REPLACE_TABLE: "replace_table",
}


@router.callback_query(F.data.in_(_MODES))
async def on_notion_setup_start(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
    profile_repo: ProfileRepo,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    mode = _MODES[callback.data]
    enabled = await profile_repo.is_enabled(callback.from_user.id, "notion")
    if (mode == "initial_connect" and enabled) or (
        mode != "initial_connect" and not enabled
    ):
        await _notify_outdated_step(callback)
        return

    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    await uc.begin(
        callback.from_user.id,
        mode,
        callback.message.chat.id,
        callback.message.message_id,
    )
    if mode == "replace_table":
        await state.set_state(SetupStates.waiting_notion_link)
        text = NotionSetup.TABLE_LINK_PROMPT
    else:
        await state.set_state(SetupStates.waiting_notion_token)
        text = NotionSetup.TOKEN_PROMPT
    await callback.message.edit_text(text, reply_markup=_cancel_keyboard())
    await callback.answer()


@router.message(SetupStates.waiting_notion_token)
async def on_notion_token(
    message: Message,
    state: FSMContext,
    bot: Bot,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not message.text or not message.from_user:
        return
    token_uc = _build_token_use_case(user_repo, encryption, notion_factory)
    setup_uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        encrypted = await token_uc.validate_and_encrypt(
            message.from_user.id, message.from_user.username, message.text.strip()
        )
    except NotionAuthError:
        await _edit_control_message(
            bot,
            setup_session_repo,
            message.from_user.id,
            f"{NotionSetup.TOKEN_INVALID}\n\n{NotionSetup.TOKEN_PROMPT}",
            _cancel_keyboard(),
        )
        return

    await setup_uc.stage_candidate_token(message.from_user.id, encrypted)
    try:
        await message.delete()
    except Exception:
        logger.warning("Could not delete validated Notion token message")
    await state.set_state(SetupStates.waiting_notion_link)
    await _edit_control_message(
        bot,
        setup_session_repo,
        message.from_user.id,
        NotionSetup.LINK_PROMPT,
        _cancel_keyboard(),
    )


@router.callback_query(F.data == NotionSetup.CALLBACK_CANCEL)
async def on_notion_setup_cancel(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
    profile_repo: ProfileRepo,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    await uc.cancel(callback.from_user.id)
    await state.clear()
    enabled = await profile_repo.is_enabled(callback.from_user.id, "notion")
    text, keyboard = profile_handler.notion_detail(enabled)
    await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer("Настройка отменена")


# --- Step 1: Receive Notion link ---

@router.message(SetupStates.waiting_notion_link)
async def on_notion_link(
    message: Message,
    state: FSMContext,
    bot: Bot,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not message.text or not message.from_user:
        return

    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )

    try:
        database_id, all_fields, title_fields = await uc.start_setup(
            message.from_user.id, message.text.strip()
        )
    except InvalidNotionUrlError:
        await _edit_control_message(
            bot, setup_session_repo, message.from_user.id,
            "Не удалось извлечь ID базы данных из ссылки. Попробуйте ещё раз.\n\n"
            + NotionSetup.LINK_PROMPT,
            _cancel_keyboard(),
        )
        return
    except TokenNotFoundError:
        await state.clear()
        await _edit_control_message(
            bot, setup_session_repo, message.from_user.id,
            NotionSetup.ACTIVE_TOKEN_REQUIRED,
            InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text=NotionSetup.BUTTON_REPLACE_TOKEN,
                    callback_data=NotionSetup.CALLBACK_REPLACE_TOKEN,
                )
            ]]),
        )
        return
    except TableNotSuitableError as e:
        await _edit_control_message(
            bot, setup_session_repo, message.from_user.id,
            f"{e}\n\n{NotionSetup.LINK_PROMPT}", _cancel_keyboard(),
        )
        return
    except BotDomainError as e:
        await _edit_control_message(
            bot, setup_session_repo, message.from_user.id,
            f"{e}\n\n{NotionSetup.LINK_PROMPT}", _cancel_keyboard(),
        )
        return

    await state.set_state(SetupStates.waiting_title_field)
    keyboard = _fields_keyboard(title_fields, "setup_title")
    try:
        await message.delete()
    except Exception:
        logger.warning("Could not delete validated Notion table link message")
    await _edit_control_message(
        bot,
        setup_session_repo,
        message.from_user.id,
        "Выберите поле, которое отображает <b>название задачи</b>:",
        reply_markup=keyboard,
    )


# --- Step 2: Select title field ---

@router.callback_query(SetupStates.waiting_title_field, F.data.startswith("setup_title:"))
async def on_title_selected(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    try:
        field_name = await _selected_field_name(
            setup_session_repo,
            callback.from_user.id,
            callback.data.split(":", 1)[1],
            {"title"},
        )
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    if field_name is None:
        await _notify_outdated_step(callback)
        return
    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        status_fields = await uc.set_title_field(callback.from_user.id, field_name)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    await state.set_state(SetupStates.waiting_status_field)
    keyboard = _fields_keyboard(status_fields, "setup_status")
    await callback.message.edit_text(
        f"Название задачи: <b>{field_name}</b>\n\n"
        "Выберите поле, которое отвечает за <b>статус задачи</b>:",
        reply_markup=keyboard,
    )
    await callback.answer()


# --- Step 3: Select status field ---

@router.callback_query(SetupStates.waiting_status_field, F.data.startswith("setup_status:"))
async def on_status_selected(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    try:
        field_name = await _selected_field_name(
            setup_session_repo,
            callback.from_user.id,
            callback.data.split(":", 1)[1],
            STATUS_TYPES,
        )
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    if field_name is None:
        await _notify_outdated_step(callback)
        return
    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        field_type, options = await uc.set_status_field(callback.from_user.id, field_name)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    if field_type == "checkbox":
        # Skip done_values, go to date
        date_fields = await uc.get_date_fields(callback.from_user.id)
        await state.set_state(SetupStates.waiting_date_field)
        keyboard = _fields_keyboard(date_fields, "setup_date", skip=True)
        await callback.message.edit_text(
            f"Статус: <b>{field_name}</b> (checkbox — true = выполнено)\n\n"
            "Выберите поле <b>даты/дедлайна</b> (или пропустите):",
            reply_markup=keyboard,
        )
    else:
        # Need to select done values
        await state.update_data(done_options=options, selected_done=[])
        await state.set_state(SetupStates.waiting_done_values)
        keyboard = _done_values_keyboard(options, [])
        await callback.message.edit_text(
            f"Статус: <b>{field_name}</b> ({field_type})\n\n"
            "Выберите значения, которые означают <b>«задача выполнена»</b>.\n"
            "Нажмите на значение для выбора/отмены, затем «Подтвердить»:",
            reply_markup=keyboard,
        )
    await callback.answer()


def _done_values_keyboard(
    options: list[str], selected: list[str]
) -> InlineKeyboardMarkup:
    buttons = []
    for index, opt in enumerate(options):
        mark = "✓ " if opt in selected else ""
        buttons.append([InlineKeyboardButton(
            text=f"{mark}{opt}",
            callback_data=f"setup_done_toggle:{index}",
        )])
    buttons.append([InlineKeyboardButton(text="Подтвердить", callback_data="setup_done_confirm")])
    buttons.append([InlineKeyboardButton(
        text=NotionSetup.BUTTON_CANCEL,
        callback_data=NotionSetup.CALLBACK_CANCEL,
    )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# --- Step 3b: Toggle done values ---

@router.callback_query(SetupStates.waiting_done_values, F.data.startswith("setup_done_toggle:"))
async def on_done_toggle(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    try:
        value = data.get("done_options", [])[int(callback.data.split(":", 1)[1])]
    except (IndexError, ValueError):
        await _notify_outdated_step(callback)
        return
    selected = data.get("selected_done", [])
    if value in selected:
        selected.remove(value)
    else:
        selected.append(value)
    await state.update_data(selected_done=selected)

    options = data.get("done_options", [])
    keyboard = _done_values_keyboard(options, selected)
    await callback.message.edit_reply_markup(reply_markup=keyboard)
    await callback.answer()


# --- Step 3c: Confirm done values ---

@router.callback_query(SetupStates.waiting_done_values, F.data == "setup_done_confirm")
async def on_done_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    data = await state.get_data()
    selected = data.get("selected_done", [])
    if not selected:
        await callback.answer("Выберите хотя бы одно значение!", show_alert=True)
        return

    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        await uc.set_done_values(callback.from_user.id, selected)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    try:
        date_fields = await uc.get_date_fields(callback.from_user.id)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return
    await state.set_state(SetupStates.waiting_date_field)
    keyboard = _fields_keyboard(date_fields, "setup_date", skip=True)
    await callback.message.edit_text(
        f"Значения «выполнено»: <b>{', '.join(selected)}</b>\n\n"
        "Выберите поле <b>даты/дедлайна</b> (или пропустите):",
        reply_markup=keyboard,
    )
    await callback.answer()


# --- Step 4: Select date field ---

@router.callback_query(SetupStates.waiting_date_field, F.data.startswith("setup_date:"))
async def on_date_selected(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    try:
        date_value = await _selected_field_name(
            setup_session_repo,
            callback.from_user.id,
            callback.data.split(":", 1)[1],
            DATE_TYPES,
        )
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return

    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        await uc.set_date_field(callback.from_user.id, date_value)
        project_fields = await uc.get_project_fields(callback.from_user.id)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    await state.set_state(SetupStates.waiting_project_field)
    keyboard = _project_fields_keyboard(project_fields, "setup_project", skip=True)

    date_text = f"<b>{date_value}</b>" if date_value else "пропущено"
    await callback.message.edit_text(
        f"Дата: {date_text}\n\n"
        "Выберите поле <b>проекта</b> (или пропустите):",
        reply_markup=keyboard,
    )
    await callback.answer()


# --- Step 5: Select project field ---

@router.callback_query(SetupStates.waiting_project_field, F.data.startswith("setup_project:"))
async def on_project_selected(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    try:
        project_value = await _selected_field_name(
            setup_session_repo,
            callback.from_user.id,
            callback.data.split(":", 1)[1],
            PROJECT_TYPES,
            external_relation_only=True,
        )
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return

    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        await uc.set_project_field(callback.from_user.id, project_value)
        description_fields = await uc.get_description_fields(callback.from_user.id)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    await state.set_state(SetupStates.waiting_description_field)
    keyboard = _fields_keyboard(description_fields, "setup_description", skip=True)
    project_text = f"<b>{project_value}</b>" if project_value else "пропущено"
    await callback.message.edit_text(
        f"Проект: {project_text}\n\n"
        "Выберите текстовое поле <b>описания задачи</b> (или пропустите):",
        reply_markup=keyboard,
    )
    await callback.answer()


# --- Step 6: Select description field and confirm mappings ---

@router.callback_query(
    SetupStates.waiting_description_field,
    F.data.startswith("setup_description:"),
)
async def on_description_selected(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        description_value = await _selected_field_name(
            setup_session_repo,
            callback.from_user.id,
            callback.data.split(":", 1)[1],
            DESCRIPTION_TYPES,
        )
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        await uc.set_description_field(callback.from_user.id, description_value)
        mappings = await uc.preview_mappings(callback.from_user.id)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    await state.set_state(SetupStates.waiting_mapping_confirmation)
    await callback.message.edit_text(
        NotionSetup.mapping_confirmation(mappings),
        reply_markup=_mapping_confirmation_keyboard(),
    )
    await callback.answer()


@router.callback_query(
    SetupStates.waiting_mapping_confirmation,
    F.data == NotionSetup.CALLBACK_RESTART_MAPPING,
)
async def on_mapping_restart(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        title_fields = await uc.restart_mapping(callback.from_user.id)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return

    await state.set_state(SetupStates.waiting_title_field)
    await callback.message.edit_text(
        "Выберите поле, которое отображает <b>название задачи</b>:",
        reply_markup=_fields_keyboard(title_fields, "setup_title"),
    )
    await callback.answer()


@router.callback_query(
    SetupStates.waiting_mapping_confirmation,
    F.data == NotionSetup.CALLBACK_CONFIRM_MAPPING,
)
async def on_mapping_confirmed(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: ConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    db_session: AsyncSession,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    project_page_fetcher: ProjectPageFetcher,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    uc = _build_use_case(
        user_repo, token_repo, config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        finalized = await uc.finalize_setup(callback.from_user.id)
    except SetupIncompleteError:
        await _notify_outdated_step(callback)
        return
    except BotDomainError as e:
        await _restart_setup_with_error(callback, state, str(e))
        return

    projects_enabled = await profile_repo.is_enabled(callback.from_user.id, "projects")
    if finalized.requires_project_mapping and projects_enabled:
        mapping_uc = _build_project_mapping_use_case(
            project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
        )
        encrypted_token = await token_repo.get_token(callback.from_user.id)
        if not encrypted_token:
            await _restart_setup_with_error(callback, state, "Notion-токен не найден.")
            return
        client = notion_factory.create(encryption.decrypt(encrypted_token))
        try:
            preparation = await mapping_uc.prepare(
                callback.from_user.id, finalized.config.id, client
            )
        finally:
            await client.aclose()
        if preparation.projects:
            pages = [{"id": page.id, "title": page.title} for page in preparation.pages]
            await state.set_state(SetupStates.waiting_project_mapping)
            await state.update_data(
                mapping_config_id=finalized.config.id,
                mapping_remaining=[project.id for project in preparation.projects if project.id is not None],
                mapping_project_names={str(project.id): project.name for project in preparation.projects if project.id is not None},
                mapping_pages=pages,
                mapping_changed_ids=[],
                finalized_mode=finalized.mode,
                finalized_requires_backfill=finalized.requires_backfill,
            )
            await _render_next_project_mapping(callback, state)
            await callback.answer()
            return

    if finalized.requires_project_mapping:
        await config_repo.set_sync_ready(finalized.config.id, True)
    await setup_session_repo.delete(callback.from_user.id)
    await _complete_finalized_setup(
        callback, state, finalized, task_repo, notion_sync, profile_repo, db_session
    )


async def _render_next_project_mapping(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    data = await state.get_data()
    remaining = data.get("mapping_remaining", [])
    if not remaining:
        await callback.message.edit_text(
            "Все локальные проекты обработаны. Нажмите «Готово», чтобы продолжить.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="Готово",
                    callback_data=f"setup_project_map_done:{data['mapping_config_id']}",
                )
            ]]),
        )
        return
    project_id = remaining[0]
    name = data.get("mapping_project_names", {}).get(str(project_id), "Проект")
    await callback.message.edit_text(
        f"Сопоставьте локальный проект <b>{name}</b> со страницей Notion:",
        reply_markup=_project_mapping_keyboard(
            data["mapping_config_id"], project_id, data.get("mapping_pages", [])
        ),
    )


@router.callback_query(
    SetupStates.waiting_project_mapping,
    F.data.startswith("setup_project_map:"),
)
async def on_project_mapping_choice(
    callback: CallbackQuery,
    state: FSMContext,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo: TaskRepo,
    config_repo: ConfigRepo,
    project_page_fetcher: ProjectPageFetcher,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        _, config_raw, project_raw, page_raw = callback.data.split(":", 3)
        config_id, project_id = int(config_raw), int(project_raw)
    except ValueError:
        await _notify_outdated_step(callback)
        return
    data = await state.get_data()
    remaining = data.get("mapping_remaining", [])
    if config_id != data.get("mapping_config_id") or not remaining or project_id != remaining[0]:
        await _notify_outdated_step(callback)
        return
    if page_raw == "auto":
        await state.update_data(mapping_remaining=[])
        await _render_next_project_mapping(callback, state)
        await callback.answer()
        return
    page_id = None if page_raw == "none" else page_raw
    mapping_uc = _build_project_mapping_use_case(
        project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
    )
    try:
        await mapping_uc.save_choice(
            callback.from_user.id,
            config_id,
            project_id,
            page_id,
            {page["id"] for page in data.get("mapping_pages", [])},
        )
    except BotDomainError:
        await callback.answer("Эта страница уже сопоставлена другому проекту.", show_alert=True)
        return
    changed = list(data.get("mapping_changed_ids", []))
    if project_id not in changed:
        changed.append(project_id)
    await state.update_data(
        mapping_remaining=remaining[1:], mapping_changed_ids=changed
    )
    await _render_next_project_mapping(callback, state)
    await callback.answer()


@router.callback_query(
    SetupStates.waiting_project_mapping,
    F.data.startswith("setup_project_map_done:"),
)
async def on_project_mapping_done(
    callback: CallbackQuery,
    state: FSMContext,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo: TaskRepo,
    config_repo: ConfigRepo,
    project_page_fetcher: ProjectPageFetcher,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        config_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await _notify_outdated_step(callback)
        return
    data = await state.get_data()
    if config_id != data.get("mapping_config_id"):
        await _notify_outdated_step(callback)
        return
    project_ids = set(data.get("mapping_changed_ids", []))
    mapping_uc = _build_project_mapping_use_case(
        project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
    )
    count = await mapping_uc.preview_apply(callback.from_user.id, project_ids)
    await state.set_state(SetupStates.waiting_project_mapping_apply)
    await callback.message.edit_text(
        Projects.mapping_apply_question(count),
        reply_markup=_project_mapping_apply_keyboard(config_id),
    )
    await callback.answer()


@router.callback_query(
    SetupStates.waiting_project_mapping_apply,
    F.data.startswith("setup_project_map_apply:"),
)
async def on_project_mapping_apply(
    callback: CallbackQuery,
    state: FSMContext,
    project_repo: ProjectRepo,
    project_mapping_repo: ProjectMappingRepo,
    task_repo: TaskRepo,
    config_repo: ConfigRepo,
    project_page_fetcher: ProjectPageFetcher,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    db_session: AsyncSession,
    setup_session_repo: SetupSessionRepo,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        _, config_raw, decision = callback.data.rsplit(":", 2)
        config_id = int(config_raw)
    except ValueError:
        await _notify_outdated_step(callback)
        return
    if decision not in {"yes", "no"}:
        await _notify_outdated_step(callback)
        return
    data = await state.get_data()
    if config_id != data.get("mapping_config_id"):
        await _notify_outdated_step(callback)
        return
    mapping_uc = _build_project_mapping_use_case(
        project_repo, project_mapping_repo, task_repo, config_repo, project_page_fetcher
    )
    if decision == "yes":
        changed = await mapping_uc.apply(
            callback.from_user.id, set(data.get("mapping_changed_ids", []))
        )
    else:
        changed = 0
    await config_repo.set_sync_ready(config_id, True)
    config = await config_repo.get_by_id(callback.from_user.id, config_id)
    if config is None:
        await _notify_outdated_step(callback)
        return
    finalized = FinalizedSetup(
        mode=data.get("finalized_mode", "initial_connect"),
        config=config,
        requires_backfill=bool(data.get("finalized_requires_backfill")),
    )
    await setup_session_repo.delete(callback.from_user.id)
    await _complete_finalized_setup(
        callback, state, finalized, task_repo, notion_sync, profile_repo, db_session
    )
    if decision == "yes" and changed:
        notion_sync.schedule_sync(callback.from_user.id)


async def _complete_finalized_setup(
    callback: CallbackQuery,
    state: FSMContext,
    finalized: FinalizedSetup,
    task_repo: TaskRepo,
    notion_sync: NotionSync,
    profile_repo: ProfileRepo,
    db_session: AsyncSession,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    if finalized.mode == "initial_connect":
        await profile_repo.set_feature(callback.from_user.id, "notion", True)

    if finalized.requires_backfill:
        tasks = await task_repo.list_all(callback.from_user.id)
        batch = await NotionImportRepo(db_session).create_batch(
            callback.from_user.id,
            finalized.config.id,
            finalized.mode,
            [task.id for task in tasks if task.id is not None],
        )
        await db_session.commit()
        await state.set_state(SetupStates.waiting_notion_backfill_decision)
        await callback.message.edit_text(
            NotionSetup.backfill_question(len(tasks)),
            reply_markup=_backfill_keyboard(batch.id),
        )
        await callback.answer("Настройка завершена")
        return

    await state.clear()
    await db_session.commit()
    await callback.message.edit_text(NotionSetup.SYNCING)
    try:
        await notion_sync.sync_user(callback.from_user.id)
        count = len(await task_repo.list_all(callback.from_user.id))
        await callback.message.edit_text(NotionSetup.sync_done(count))
    except Exception:
        logger.exception("Initial sync failed for user %d", callback.from_user.id)
        await callback.message.edit_text(NotionSetup.SYNC_FAILED)
    await callback.answer("Настройка завершена")


@router.callback_query(
    SetupStates.waiting_notion_backfill_decision,
    F.data.startswith("notion_backfill:"),
)
async def on_notion_backfill(
    callback: CallbackQuery,
    state: FSMContext,
    task_repo: TaskRepo,
    config_repo: ConfigRepo,
    token_repo: TokenRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    notion_sync: NotionSync,
    db_session: AsyncSession,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    try:
        _, batch_id_raw, action = callback.data.split(":", 2)
        batch_id = int(batch_id_raw)
    except ValueError:
        await callback.answer()
        return
    if action not in {"yes", "no", "retry"}:
        await callback.answer()
        return

    use_case = _build_backfill_use_case(
        db_session,
        task_repo,
        config_repo,
        token_repo,
        encryption,
        notion_factory,
    )
    try:
        if action == "no":
            await use_case.reject(callback.from_user.id, batch_id)
            await state.clear()
            await callback.message.edit_text(NotionSetup.backfill_done(0))
        else:
            await callback.message.edit_text(NotionSetup.BACKFILLING)
            result = await (
                use_case.retry(callback.from_user.id, batch_id)
                if action == "retry"
                else use_case.accept(callback.from_user.id, batch_id)
            )
            if result.complete:
                await state.clear()
                await callback.message.edit_text(
                    NotionSetup.backfill_done(result.imported_count)
                )
            else:
                await callback.message.edit_text(
                    NotionSetup.backfill_partial(
                        result.imported_count, result.failed_count
                    ),
                    reply_markup=_backfill_keyboard(batch_id, retry=True),
                )
                await callback.answer()
                return
    except BotDomainError:
        await callback.message.edit_text(
            NotionSetup.SYNC_FAILED,
            reply_markup=_backfill_keyboard(batch_id, retry=True),
        )
        await callback.answer()
        return

    try:
        await notion_sync.sync_user(callback.from_user.id)
    except Exception:
        logger.exception("Sync after Notion backfill failed for user %d", callback.from_user.id)
    await callback.answer()
