from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.domain.entities.profile import FEATURES, Feature
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.messages import NotionSetup, Settings
from aiogram.fsm.context import FSMContext
from app.transport.settings_navigation import rows_of, with_parent_back

router = Router()

_DETAILS = {
    "notion": "Синхронизируйте задачи с вашим Notion. Это необязательно: бот продолжит работать и без него.",
    "ai": "AI сможет улучшать формулировки задач, предлагать следующий шаг и помогать с планированием.",
    "habits": "Отмечайте регулярные действия и следите за сериями.",
    "projects": "Группируйте задачи по направлениям работы.",
    "inbox": "Сохраняйте мысли без создания задач и разбирайте их позже.",
}
_LABELS = {
    "notion": "Notion",
    "ai": "AI-помощник",
    "habits": "Привычки",
    "projects": "Проекты",
    "inbox": "Разбор входящих",
}


def _profile_keyboard(enabled: frozenset[Feature]) -> InlineKeyboardMarkup:
    buttons = []
    for feature in FEATURES:
        suffix = "🔌" if feature in enabled else "🚫"
        buttons.append(InlineKeyboardButton(
            text=f"{_LABELS[feature]} — {suffix}",
            callback_data=f"profile_feature:{feature}",
        ))
    return InlineKeyboardMarkup(inline_keyboard=rows_of(buttons, 2))


def _menu_text(enabled: frozenset[Feature]) -> str:
    active = ", ".join(_LABELS[item] for item in FEATURES if item in enabled) or "нет"
    return Settings.page(body=f"Подключайте только то, что действительно нужно.\n\nАктивно: {active}")


def _detail(
    feature: Feature, enabled: bool, notes_notion_enabled: bool = False
) -> tuple[str, InlineKeyboardMarkup]:
    if feature == "notion":
        return notion_detail(enabled)
    if enabled:
        rows = [[InlineKeyboardButton(text="Выключить", callback_data=f"profile_disable:{feature}")]]
        if feature == "habits":
            rows.insert(0, [InlineKeyboardButton(text="Управлять привычками", callback_data="habit_manage_open")])
        if feature == "projects":
            rows.insert(0, [InlineKeyboardButton(text="Управлять проектами", callback_data="projects_open")])
        if feature == "inbox":
            rows.insert(0, [InlineKeyboardButton(text="Разобрать входящие", callback_data="inbox_open")])
            rows.insert(1, [InlineKeyboardButton(
                text=("Изменить базу заметок Notion" if notes_notion_enabled else "Подключить базу заметок Notion"),
                callback_data="notes_setup:start",
            )])
            if notes_notion_enabled:
                rows.insert(2, [InlineKeyboardButton(
                    text="Отключить синхронизацию заметок",
                    callback_data="notes_setup:disable",
                )])
        status = "Сейчас включено. Данные сохранятся, если выключить функцию."
    else:
        rows = [[InlineKeyboardButton(text="Подключить", callback_data=f"profile_enable:{feature}")]]
        status = "Функция выключена по умолчанию."
    return Settings.page(
        _LABELS[feature], body=f"{_DETAILS[feature]}\n\n{status}"
    ), with_parent_back(rows, "profile_back")


def notion_detail(enabled: bool) -> tuple[str, InlineKeyboardMarkup]:
    if enabled:
        rows = [
            [InlineKeyboardButton(
                text=NotionSetup.BUTTON_REPLACE_TOKEN,
                callback_data=NotionSetup.CALLBACK_REPLACE_TOKEN,
            )],
            [InlineKeyboardButton(
                text=NotionSetup.BUTTON_REPLACE_TABLE,
                callback_data=NotionSetup.CALLBACK_REPLACE_TABLE,
            )],
            [InlineKeyboardButton(
                text=NotionSetup.BUTTON_DISABLE,
                callback_data="profile_disable:notion",
            )],
        ]
        status = NotionSetup.ENABLED_STATUS
    else:
        rows = [[InlineKeyboardButton(
            text=NotionSetup.BUTTON_CONNECT,
            callback_data=NotionSetup.CALLBACK_START,
        )]]
        status = NotionSetup.DISABLED_STATUS
    text = Settings.page(
        "Notion", body=f"{NotionSetup.DISABLED_DESCRIPTION}\n\n{status}"
    )
    return text, with_parent_back(rows, "profile_back")


async def _show(message: Message, repo: ProfileRepo, user_id: int) -> None:
    profile = await repo.get_or_create(user_id)
    await message.edit_text(_menu_text(profile.enabled_features), reply_markup=_profile_keyboard(profile.enabled_features))


@router.message(Command("settings"))
async def cmd_settings(message: Message, user_repo: UserRepo, profile_repo: ProfileRepo) -> None:
    if not message.from_user:
        return
    await user_repo.get_or_create(message.from_user.id, message.from_user.username)
    profile = await profile_repo.get_or_create(message.from_user.id)
    await message.answer(_menu_text(profile.enabled_features), reply_markup=_profile_keyboard(profile.enabled_features))


@router.callback_query(F.data == "profile_open")
async def on_profile_open(callback: CallbackQuery, user_repo: UserRepo, profile_repo: ProfileRepo) -> None:
    if not callback.message:
        await callback.answer()
        return
    await user_repo.get_or_create(callback.from_user.id, callback.from_user.username)
    await _show(callback.message, profile_repo, callback.from_user.id)
    await callback.answer()


@router.callback_query(F.data.startswith("profile_feature:"))
async def on_feature(
    callback: CallbackQuery,
    profile_repo: ProfileRepo,
    note_notion_config_repo: NoteNotionConfigRepo,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    feature = callback.data.split(":", 1)[1]
    if feature not in FEATURES:
        await callback.answer()
        return
    enabled = await profile_repo.is_enabled(callback.from_user.id, feature)
    notes_notion_enabled = (
        await note_notion_config_repo.has_active_config(callback.from_user.id)
        if feature == "inbox" else False
    )
    text, keyboard = _detail(feature, enabled, notes_notion_enabled)
    await callback.message.edit_text(text, reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("profile_enable:") | F.data.startswith("profile_disable:"))
async def on_feature_toggle(
    callback: CallbackQuery,
    profile_repo: ProfileRepo,
    config_repo: ConfigRepo,
    token_repo: TokenRepo,
    state: FSMContext | None = None,
    note_notion_config_repo: NoteNotionConfigRepo | None = None,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return
    action, feature = callback.data.split(":", 1)
    if feature not in FEATURES:
        await callback.answer()
        return
    if feature == "notion" and action == "profile_enable":
        await callback.answer("Шаг устарел. Откройте Notion заново.", show_alert=True)
        return
    enabled = action == "profile_enable"
    if feature == "notion" and not enabled:
        await config_repo.deactivate_all(callback.from_user.id)
        if (
            note_notion_config_repo is None
            or not await note_notion_config_repo.has_active_config(callback.from_user.id)
        ):
            await token_repo.delete_token(callback.from_user.id)
    await profile_repo.set_feature(callback.from_user.id, feature, enabled)
    if enabled and feature == "projects":
        await callback.message.answer("Проекты включены.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Управлять проектами", callback_data="projects_open")
        ]]))
    await _show(callback.message, profile_repo, callback.from_user.id)
    await callback.answer("Включено" if enabled else "Выключено")


@router.callback_query(F.data == "profile_back")
async def on_back(callback: CallbackQuery, profile_repo: ProfileRepo) -> None:
    if callback.message:
        await _show(callback.message, profile_repo, callback.from_user.id)
    await callback.answer()
