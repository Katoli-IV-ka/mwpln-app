from __future__ import annotations

from datetime import date

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app.application.use_cases.habit_dashboard import HabitDashboardUseCase
from app.application.use_cases.habit_settings import HabitSettingsUseCase
from app.domain.entities.habit import HabitDashboard
from app.infrastructure.database.repositories.habit_repo import HabitRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.messages import Habits as HabitMessages
from app.messages import Settings
from app.transport.settings_navigation import rows_of, with_parent_back

router = Router()


# ─── Настройки привычек ───────────────────────────────────────────────────────

@router.message(Command("habit_settings"))
async def cmd_habit_settings(message: Message, habit_repo: HabitRepo) -> None:
    if not message.from_user:
        return

    habits = await HabitSettingsUseCase(habit_repo).list_habits(message.from_user.id)
    await message.answer(
        HabitMessages.settings([(habit.emoji, habit.name) for habit in habits]),
        reply_markup=_build_settings_keyboard(),
    )


@router.callback_query(F.data == "habit_archive_menu")
async def on_habit_archive_menu(callback: CallbackQuery, habit_repo: HabitRepo) -> None:
    habits = await HabitSettingsUseCase(habit_repo).list_habits(callback.from_user.id)
    if not callback.message:
        await callback.answer()
        return
    if not habits:
        await callback.message.answer(HabitMessages.NOTHING_TO_ARCHIVE)
        await callback.answer()
        return

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{habit.emoji or ''} {habit.name}".strip(),
                    callback_data=f"habit_archive:{habit.id}",
                )
            ]
            for habit in habits
            if habit.id is not None
        ]
    )
    await callback.message.answer(
        HabitMessages.ARCHIVE_PROMPT, reply_markup=keyboard
    )
    await callback.answer()


@router.callback_query(F.data.startswith("habit_archive:"))
async def on_habit_archive(callback: CallbackQuery, habit_repo: HabitRepo) -> None:
    if not callback.data:
        await callback.answer()
        return
    try:
        habit_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True)
        return

    use_case = HabitSettingsUseCase(habit_repo)
    await use_case.archive_habit(callback.from_user.id, habit_id)
    await callback.answer(HabitMessages.TOAST_ARCHIVED)

    if callback.message:
        habits = await use_case.list_habits(callback.from_user.id)
        await callback.message.answer(
            HabitMessages.settings([(habit.emoji, habit.name) for habit in habits]),
            reply_markup=_build_settings_keyboard(),
        )


# ─── Дашборд ──────────────────────────────────────────────────────────────────

@router.message(Command("habits"))
async def cmd_habits(
    message: Message, habit_repo: HabitRepo, user_repo: UserRepo, profile_repo: ProfileRepo
) -> None:
    if not message.from_user:
        return

    if not await profile_repo.is_enabled(message.from_user.id, "habits"):
        await message.answer("Привычки выключены. Включите их в /settings.")
        return

    await user_repo.get_or_create(message.from_user.id, message.from_user.username)

    today = date.today()
    view = await HabitDashboardUseCase(habit_repo).build_dashboard(
        message.from_user.id, today
    )
    dashboard = await habit_repo.get_dashboard(message.from_user.id, today)
    if dashboard:
        await _delete_dashboard_message(message, dashboard)

    sent = await message.answer(view.text, reply_markup=view.keyboard)
    await habit_repo.save_dashboard(
        HabitDashboard(
            user_id=message.from_user.id,
            dashboard_date=today,
            chat_id=message.chat.id,
            message_id=sent.message_id,
        )
    )


@router.callback_query(
    F.data.startswith("habit_select:")
    | F.data.startswith("habit_value_add:")
    | F.data.startswith("habit_value_save:")
    | F.data.startswith("habit_done:")
    | (F.data == "habit_refresh")
    | (F.data == "habit_back")
)
async def on_habit_dashboard_action(
    callback: CallbackQuery, habit_repo: HabitRepo
) -> None:
    if not callback.data:
        await callback.answer()
        return

    today = date.today()
    use_case = HabitDashboardUseCase(habit_repo)
    result = await use_case.apply_action(callback.from_user.id, callback.data, today)
    view = await use_case.build_dashboard(
        callback.from_user.id,
        today,
        selected_habit_id=result.selected_habit_id,
        pending_value=result.pending_value,
    )

    if callback.message:
        try:
            await callback.message.edit_text(view.text, reply_markup=view.keyboard)
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return

    await callback.answer(result.answer)


# ─── Клавиатуры ───────────────────────────────────────────────────────────────

def _build_settings_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=HabitMessages.BUTTON_ADD, callback_data="habit_create_start"
                )
            ],
            [
                InlineKeyboardButton(
                    text=HabitMessages.BUTTON_ARCHIVE,
                    callback_data="habit_archive_menu",
                )
            ],
        ]
    )


def _management_keyboard(habits) -> InlineKeyboardMarkup:
    rows = rows_of([
        InlineKeyboardButton(
            text=f"{habit.emoji or ''} {habit.name}".strip(),
            callback_data=f"habit_manage_item:{habit.id}",
        ) for habit in habits if habit.id is not None
    ], 3)
    rows.append([InlineKeyboardButton(text=HabitMessages.BUTTON_ADD, callback_data="habit_create_start")])
    return with_parent_back(rows, "profile_feature:habits")


def _habit_card_keyboard(habit) -> InlineKeyboardMarkup:
    toggle = HabitMessages.BUTTON_DISABLE if habit.status == "active" else HabitMessages.BUTTON_ENABLE
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=toggle, callback_data=f"habit_manage_toggle:{habit.id}")],
        [InlineKeyboardButton(text=HabitMessages.BUTTON_EDIT, callback_data=f"habit_manage_edit:{habit.id}")],
        [InlineKeyboardButton(text=HabitMessages.BUTTON_ARCHIVE, callback_data=f"habit_manage_archive:{habit.id}")],
        [InlineKeyboardButton(text="Назад", callback_data="habit_manage_open")],
    ])


@router.callback_query(F.data == "habit_manage_open")
async def on_habit_manage_open(callback: CallbackQuery, habit_repo: HabitRepo) -> None:
    if not callback.message:
        await callback.answer(); return
    habits = await HabitSettingsUseCase(habit_repo).list_manageable(callback.from_user.id)
    await callback.message.edit_text(
        Settings.page("Привычки", body=HabitMessages.management_list(habits)),
        reply_markup=_management_keyboard(habits),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("habit_manage_item:"))
async def on_habit_manage_item(callback: CallbackQuery, habit_repo: HabitRepo) -> None:
    if not callback.message or not callback.data:
        await callback.answer(); return
    try: habit_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True); return
    habit = await habit_repo.get_habit(callback.from_user.id, habit_id)
    if not habit or habit.status == "archived":
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True); return
    await callback.message.edit_text(HabitMessages.management_list([habit]), reply_markup=_habit_card_keyboard(habit))
    await callback.answer()


@router.callback_query(F.data.startswith("habit_manage_toggle:"))
async def on_habit_manage_toggle(callback: CallbackQuery, habit_repo: HabitRepo) -> None:
    if not callback.message or not callback.data:
        await callback.answer(); return
    try: habit_id = int(callback.data.rsplit(":", 1)[1])
    except ValueError:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True); return
    habit = await HabitSettingsUseCase(habit_repo).toggle_active(callback.from_user.id, habit_id)
    if habit is None:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True); return
    await callback.message.edit_text(HabitMessages.management_list([habit]), reply_markup=_habit_card_keyboard(habit))
    await callback.answer("Включено" if habit.status == "active" else "Выключено")


# ─── Работа с сообщениями ─────────────────────────────────────────────────────

async def _delete_dashboard_message(
    message: Message, dashboard: HabitDashboard
) -> None:
    try:
        await message.bot.delete_message(
            chat_id=dashboard.chat_id, message_id=dashboard.message_id
        )
    except TelegramAPIError:
        pass
