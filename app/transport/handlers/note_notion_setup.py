from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.application.use_cases.note_notion_setup import NoteNotionSetupUseCase
from app.domain.exceptions import (
    BotDomainError,
    NotionAuthError,
    SetupIncompleteError,
    TableNotSuitableError,
)
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.setup_session_repo import SetupSessionRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.schema_reader import FieldInfo, SchemaReader
from app.transport.fsm.note_notion_setup_states import NoteNotionSetupStates
from app.transport.handlers import profile as profile_handler

logger = logging.getLogger(__name__)
router = Router()

TOKEN_PROMPT = "Отправьте Notion Integration Token для базы заметок."
LINK_PROMPT = "Отправьте ссылку на отдельную базу заметок Notion."
CANCEL = "Отмена"


def _use_case(
    user_repo: UserRepo,
    token_repo: TokenRepo,
    config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> NoteNotionSetupUseCase:
    return NoteNotionSetupUseCase(
        user_repo,
        token_repo,
        config_repo,
        setup_session_repo,
        encryption,
        notion_factory,
        schema_reader,
    )


def _cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=CANCEL, callback_data="notes_setup:cancel")
    ]])


def _fields_keyboard(fields: list[FieldInfo], callback_prefix: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=f"{field.name} ({field.field_type})",
            callback_data=f"{callback_prefix}:{index}",
        )]
        for index, field in enumerate(fields)
    ]
    rows.append([InlineKeyboardButton(text=CANCEL, callback_data="notes_setup:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _edit_control(
    bot: Bot, setup_session_repo: SetupSessionRepo, user_id: int, text: str,
    keyboard: InlineKeyboardMarkup | None = None,
) -> None:
    session = await setup_session_repo.get_or_create(user_id)
    data = session.data_json or {}
    await bot.edit_message_text(
        chat_id=data["control_chat_id"],
        message_id=data["control_message_id"],
        text=text,
        reply_markup=keyboard,
    )


async def _select_field(
    uc: NoteNotionSetupUseCase, user_id: int, raw_index: str, field_type: str
) -> str:
    try:
        index = int(raw_index)
    except ValueError as exc:
        raise SetupIncompleteError() from exc
    fields = await uc.fields_for(user_id, field_type)
    if index < 0 or index >= len(fields):
        raise SetupIncompleteError()
    return fields[index].name


@router.callback_query(F.data == "notes_setup:start")
async def on_start(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
    profile_repo: ProfileRepo,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    if not await profile_repo.is_enabled(callback.from_user.id, "inbox"):
        await callback.answer("Сначала включите «Разбор входящих».", show_alert=True)
        return
    uc = _use_case(
        user_repo, token_repo, note_notion_config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    needs_token = await uc.begin(
        callback.from_user.id, callback.message.chat.id, callback.message.message_id
    )
    await state.set_state(
        NoteNotionSetupStates.waiting_token if needs_token else NoteNotionSetupStates.waiting_link
    )
    await callback.message.edit_text(TOKEN_PROMPT if needs_token else LINK_PROMPT, reply_markup=_cancel_keyboard())
    await callback.answer()


@router.message(NoteNotionSetupStates.waiting_token)
async def on_token(
    message: Message,
    state: FSMContext,
    bot: Bot,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not message.from_user or not message.text:
        return
    uc = _use_case(
        user_repo, token_repo, note_notion_config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        await uc.validate_and_stage_token(
            message.from_user.id, message.from_user.username, message.text.strip()
        )
    except NotionAuthError:
        await _edit_control(bot, setup_session_repo, message.from_user.id, f"Не удалось проверить токен.\n\n{TOKEN_PROMPT}", _cancel_keyboard())
        return
    try:
        await message.delete()
    except Exception:
        logger.warning("Could not delete Notion notes token message")
    await state.set_state(NoteNotionSetupStates.waiting_link)
    await _edit_control(bot, setup_session_repo, message.from_user.id, LINK_PROMPT, _cancel_keyboard())


@router.message(NoteNotionSetupStates.waiting_link)
async def on_link(
    message: Message,
    state: FSMContext,
    bot: Bot,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not message.from_user or not message.text:
        return
    uc = _use_case(
        user_repo, token_repo, note_notion_config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        titles, _content = await uc.read_database(message.from_user.id, message.text.strip())
    except (BotDomainError, TableNotSuitableError) as exc:
        await _edit_control(bot, setup_session_repo, message.from_user.id, f"{exc}\n\n{LINK_PROMPT}", _cancel_keyboard())
        return
    try:
        await message.delete()
    except Exception:
        logger.warning("Could not delete Notion notes database link message")
    await state.set_state(NoteNotionSetupStates.waiting_title)
    await _edit_control(
        bot,
        setup_session_repo,
        message.from_user.id,
        "Выберите поле названия заметки:",
        _fields_keyboard(titles, "notes_setup:title"),
    )


@router.callback_query(
    NoteNotionSetupStates.waiting_title, F.data.startswith("notes_setup:title:")
)
async def on_title(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not callback.data:
        await callback.answer()
        return
    uc = _use_case(
        user_repo, token_repo, note_notion_config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        field_name = await _select_field(uc, callback.from_user.id, callback.data.rsplit(":", 1)[1], "title")
        content_fields = await uc.set_title_field(callback.from_user.id, field_name)
    except SetupIncompleteError:
        await callback.answer("Шаг устарел. Начните подключение заново.", show_alert=True)
        return
    await state.set_state(NoteNotionSetupStates.waiting_content)
    await _edit_control(
        bot, setup_session_repo, callback.from_user.id,
        "Выберите поле с текстом заметки:", _fields_keyboard(content_fields, "notes_setup:content"),
    )
    await callback.answer()


@router.callback_query(
    NoteNotionSetupStates.waiting_content, F.data.startswith("notes_setup:content:")
)
async def on_content(
    callback: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
) -> None:
    if not callback.data:
        await callback.answer()
        return
    uc = _use_case(
        user_repo, token_repo, note_notion_config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    try:
        field_name = await _select_field(uc, callback.from_user.id, callback.data.rsplit(":", 1)[1], "rich_text")
        await uc.finish(callback.from_user.id, field_name)
    except SetupIncompleteError:
        await callback.answer("Шаг устарел. Начните подключение заново.", show_alert=True)
        return
    await state.clear()
    if callback.message:
        await callback.message.edit_text("База заметок Notion подключена.")
    await callback.answer()


@router.callback_query(F.data == "notes_setup:cancel")
async def on_cancel(
    callback: CallbackQuery,
    state: FSMContext,
    user_repo: UserRepo,
    token_repo: TokenRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
    setup_session_repo: SetupSessionRepo,
    encryption: TokenEncryption,
    notion_factory: NotionClientFactory,
    schema_reader: SchemaReader,
    profile_repo: ProfileRepo,
) -> None:
    uc = _use_case(
        user_repo, token_repo, note_notion_config_repo, setup_session_repo,
        encryption, notion_factory, schema_reader,
    )
    await uc.cancel(callback.from_user.id)
    await state.clear()
    if callback.message:
        connected = await note_notion_config_repo.has_active_config(callback.from_user.id)
        text, keyboard = profile_handler._detail("inbox", True, connected)
        await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer("Настройка отменена")


@router.callback_query(F.data == "notes_setup:disable")
async def on_disable(
    callback: CallbackQuery,
    note_notion_config_repo: NoteNotionConfigRepo,
    profile_repo: ProfileRepo,
) -> None:
    await note_notion_config_repo.deactivate(callback.from_user.id)
    if callback.message:
        enabled = await profile_repo.is_enabled(callback.from_user.id, "inbox")
        text, keyboard = profile_handler._detail("inbox", enabled, False)
        await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer("Синхронизация заметок отключена")
