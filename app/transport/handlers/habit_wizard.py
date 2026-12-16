from __future__ import annotations

import re

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app.application.use_cases.habit_settings import HabitSettingsUseCase
from app.domain.exceptions import BotDomainError
from app.infrastructure.database.repositories.habit_repo import HabitRepo
from app.infrastructure.database.repositories.user_repo import UserRepo
from app.messages import Habits as HabitMessages, Settings
from app.transport.fsm.habit_states import HabitCreateStates

router = Router()

TRACKING_TYPES = ("boolean", "number", "duration")


def _with_cancel(keyboard: InlineKeyboardMarkup | None = None) -> InlineKeyboardMarkup:
    rows = list(keyboard.inline_keyboard) if keyboard else []
    rows.append([InlineKeyboardButton(text="Отмена", callback_data="habit_wizard_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ─── Визард создания ──────────────────────────────────────────────────────────

async def begin_habit_creation(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.message:
        return
    await state.clear()
    await state.set_state(HabitCreateStates.waiting_name)
    await state.update_data(
        creation_message_chat_id=callback.message.chat.id,
        creation_message_id=callback.message.message_id,
    )
    await callback.message.edit_text(
        Settings.page(
            "Привычки", "Создание",
            body=HabitMessages.creation_prompt(HabitMessages.ASK_NAME, ""),
        ),
        reply_markup=_with_cancel(),
    )


@router.callback_query(F.data == "habit_wizard_cancel")
async def on_habit_wizard_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_text("Настройка привычки отменена.")
    await callback.answer()

@router.callback_query(F.data == "habit_create_start")
async def on_habit_create_start(callback: CallbackQuery, state: FSMContext) -> None:
    await begin_habit_creation(callback, state)
    await callback.answer()


@router.message(HabitCreateStates.waiting_name)
async def on_habit_name(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    await state.update_data(name=message.text.strip())
    await _delete_user_input(message)
    await state.set_state(HabitCreateStates.waiting_tracking_type)
    await _edit_creation_prompt(
        message,
        state,
        HabitMessages.ASK_TRACKING_TYPE,
        reply_markup=_build_tracking_type_keyboard(),
    )


@router.callback_query(F.data.startswith("habit_create_tracking_type:"))
async def on_habit_tracking_type(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return

    tracking_type = callback.data.split(":", 1)[1]
    if tracking_type not in TRACKING_TYPES:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True)
        return

    await state.update_data(
        tracking_type=tracking_type,
        tracking_mode=_derive_tracking_mode(tracking_type),
    )
    data = await state.get_data()

    # Для привычки-факта величины нет, поэтому шаг единицы измерения пропускаем.
    if _needs_unit(data):
        await state.set_state(HabitCreateStates.waiting_primary_unit)
        await callback.message.edit_text(
            HabitMessages.creation_prompt(
                HabitMessages.ASK_UNIT, _format_creation_summary(data)
            ),
            reply_markup=_build_skip_unit_keyboard(),
        )
    else:
        await state.set_state(HabitCreateStates.waiting_goal_type)
        await callback.message.edit_text(
            HabitMessages.creation_prompt(
                HabitMessages.ASK_GOAL_TYPE, _format_creation_summary(data)
            ),
            reply_markup=_build_goal_type_keyboard(),
        )
    await callback.answer()


@router.message(HabitCreateStates.waiting_tracking_type)
async def on_habit_tracking_type_text(message: Message, state: FSMContext) -> None:
    tracking_type = _parse_tracking_type(message.text or "")
    await _delete_user_input(message)
    if not tracking_type:
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.TRACKING_TYPE_INVALID,
            reply_markup=_build_tracking_type_keyboard(),
        )
        return

    await state.update_data(
        tracking_type=tracking_type,
        tracking_mode=_derive_tracking_mode(tracking_type),
    )
    data = await state.get_data()

    if _needs_unit(data):
        await state.set_state(HabitCreateStates.waiting_primary_unit)
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.ASK_UNIT,
            reply_markup=_build_skip_unit_keyboard(),
        )
    else:
        await state.set_state(HabitCreateStates.waiting_goal_type)
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.ASK_GOAL_TYPE,
            reply_markup=_build_goal_type_keyboard(),
        )


@router.message(HabitCreateStates.waiting_primary_unit)
async def on_habit_primary_unit(message: Message, state: FSMContext) -> None:
    unit = (message.text or "").strip()
    await _delete_user_input(message)
    await state.update_data(primary_unit=unit if unit and unit != "-" else None)
    await state.set_state(HabitCreateStates.waiting_goal_type)
    await _edit_creation_prompt(
        message,
        state,
        HabitMessages.ASK_GOAL_TYPE,
        reply_markup=_build_goal_type_keyboard(),
    )


@router.callback_query(F.data == "habit_create_unit_skip")
async def on_habit_unit_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(primary_unit=None)
    await state.set_state(HabitCreateStates.waiting_goal_type)
    if callback.message:
        data = await state.get_data()
        await callback.message.edit_text(
            HabitMessages.creation_prompt(
                HabitMessages.ASK_GOAL_TYPE, _format_creation_summary(data)
            ),
            reply_markup=_build_goal_type_keyboard(),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("habit_create_goal_type:"))
async def on_habit_goal_type(
    callback: CallbackQuery,
    state: FSMContext,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return

    goal_type = callback.data.split(":", 1)[1]
    if not goal_type:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True)
        return

    await state.update_data(goal_type=goal_type)
    data = await state.get_data()

    if goal_type in {"weekly_count", "monthly_count"}:
        await state.set_state(HabitCreateStates.waiting_goal_target)
        await callback.message.edit_text(
            HabitMessages.creation_prompt(
                HabitMessages.ASK_GOAL_TARGET, _format_creation_summary(data)
            ),
            reply_markup=_build_goal_target_keyboard(),
        )
        await callback.answer()
        return

    await _advance_after_goal(
        callback.message, state, data, callback.from_user.id, habit_repo, user_repo
    )
    await callback.answer()


@router.message(HabitCreateStates.waiting_goal_type)
async def on_habit_goal_type_text(
    message: Message,
    state: FSMContext,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    goal_type = _parse_goal_type(message.text or "")
    await _delete_user_input(message)
    if not goal_type or not message.from_user:
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.GOAL_TYPE_INVALID,
            reply_markup=_build_goal_type_keyboard(),
        )
        return

    await state.update_data(goal_type=goal_type)
    data = await state.get_data()

    if goal_type in {"weekly_count", "monthly_count"}:
        await state.set_state(HabitCreateStates.waiting_goal_target)
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.ASK_GOAL_TARGET,
            reply_markup=_build_goal_target_keyboard(),
        )
        return

    await _advance_after_goal(
        message, state, data, message.from_user.id, habit_repo, user_repo
    )


@router.callback_query(F.data.startswith("habit_create_goal_target:"))
async def on_habit_goal_target_button(
    callback: CallbackQuery,
    state: FSMContext,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    if not callback.data or not callback.message:
        await callback.answer()
        return

    raw = callback.data.split(":", 1)[1]
    data = await state.get_data()

    if raw == "custom":
        await callback.message.edit_text(
            HabitMessages.creation_prompt(
                HabitMessages.ASK_GOAL_TARGET_CUSTOM, _format_creation_summary(data)
            )
        )
        await callback.answer()
        return

    try:
        target = int(raw)
    except ValueError:
        await callback.answer(HabitMessages.ACTION_FAILED, show_alert=True)
        return

    await state.update_data(goal_target=target)
    await _advance_after_goal(
        callback.message,
        state,
        data | {"goal_target": target},
        callback.from_user.id,
        habit_repo,
        user_repo,
    )
    await callback.answer()


@router.message(HabitCreateStates.waiting_goal_target)
async def on_habit_goal_target(
    message: Message,
    state: FSMContext,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    await _delete_user_input(message)
    try:
        target = int((message.text or "").strip())
    except ValueError:
        await _edit_creation_prompt(
            message, state, HabitMessages.ASK_GOAL_TARGET_CUSTOM
        )
        return

    if not message.from_user:
        return

    await state.update_data(goal_target=target)
    data = await state.get_data()
    await _advance_after_goal(
        message, state, data, message.from_user.id, habit_repo, user_repo
    )


@router.message(HabitCreateStates.waiting_quick_add_values)
async def on_habit_quick_values(
    message: Message,
    state: FSMContext,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    values = _parse_quick_add_values(message.text or "")
    await _delete_user_input(message)
    if not values or not message.from_user:
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.QUICK_VALUES_INVALID,
            reply_markup=_build_skip_quick_values_keyboard(),
        )
        return

    await state.update_data(quick_add_values=values)
    await _create_habit_now(
        message, state, message.from_user.id, habit_repo, user_repo
    )


@router.callback_query(F.data == "habit_create_quick_skip")
async def on_habit_quick_skip(
    callback: CallbackQuery,
    state: FSMContext,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    if not callback.message:
        await callback.answer()
        return
    await _create_habit_now(
        callback.message, state, callback.from_user.id, habit_repo, user_repo
    )
    await callback.answer()


# ─── Клавиатуры ───────────────────────────────────────────────────────────────

def _build_tracking_type_keyboard() -> InlineKeyboardMarkup:
    return _with_cancel(InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Факт", callback_data="habit_create_tracking_type:boolean"
                ),
                InlineKeyboardButton(
                    text="Число", callback_data="habit_create_tracking_type:number"
                ),
                InlineKeyboardButton(
                    text="Время", callback_data="habit_create_tracking_type:duration"
                ),
            ]
        ]
    ))


def _build_skip_unit_keyboard() -> InlineKeyboardMarkup:
    return _with_cancel(InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=HabitMessages.BUTTON_SKIP,
                    callback_data="habit_create_unit_skip",
                )
            ]
        ]
    ))


def _build_goal_type_keyboard() -> InlineKeyboardMarkup:
    return _with_cancel(InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Каждый день", callback_data="habit_create_goal_type:daily"
                )
            ],
            [
                InlineKeyboardButton(
                    text="N раз в неделю",
                    callback_data="habit_create_goal_type:weekly_count",
                )
            ],
            [
                InlineKeyboardButton(
                    text="Без регулярности",
                    callback_data="habit_create_goal_type:optional",
                )
            ],
        ]
    ))


def _build_goal_target_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=str(value), callback_data=f"habit_create_goal_target:{value}"
        )
        for value in (2, 3, 4, 5, 6)
    ]
    buttons.append(
        InlineKeyboardButton(
            text=HabitMessages.BUTTON_OTHER,
            callback_data="habit_create_goal_target:custom",
        )
    )
    return _with_cancel(InlineKeyboardMarkup(inline_keyboard=[buttons]))


def _build_skip_quick_values_keyboard() -> InlineKeyboardMarkup:
    return _with_cancel(InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=HabitMessages.BUTTON_SKIP,
                    callback_data="habit_create_quick_skip",
                )
            ]
        ]
    ))


# ─── Логика шагов ─────────────────────────────────────────────────────────────

def _needs_unit(data: dict) -> bool:
    """У привычки-факта нет величины, поэтому единица измерения не нужна."""
    return data.get("tracking_type") != "boolean"


def _needs_quick_values(data: dict) -> bool:
    return data.get("tracking_type") != "boolean"


def _derive_tracking_mode(tracking_type: str) -> str:
    return "single_entry" if tracking_type == "boolean" else "daily_accumulator"


async def _advance_after_goal(
    message: Message,
    state: FSMContext,
    data: dict,
    user_id: int,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    if _needs_quick_values(data):
        await state.set_state(HabitCreateStates.waiting_quick_add_values)
        await _edit_creation_prompt(
            message,
            state,
            HabitMessages.ASK_QUICK_VALUES,
            reply_markup=_build_skip_quick_values_keyboard(),
        )
        return
    await _create_habit_now(message, state, user_id, habit_repo, user_repo)


async def _create_habit_now(
    message: Message,
    state: FSMContext,
    user_id: int,
    habit_repo: HabitRepo,
    user_repo: UserRepo,
) -> None:
    """Финального подтверждения нет — создаём сразу после последнего вопроса."""
    data = await state.get_data()
    chat_id = data.get("creation_message_chat_id")
    message_id = data.get("creation_message_id")
    await state.clear()

    await user_repo.get_or_create(user_id, None)
    try:
        habit = await HabitSettingsUseCase(habit_repo).create_habit(user_id, data)
        text = HabitMessages.created(habit.name)
    except BotDomainError as exc:
        text = str(exc)

    if chat_id and message_id:
        try:
            await message.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=text
            )
            return
        except TelegramBadRequest:
            pass
    await message.answer(text)


# ─── Форматирование и разбор ──────────────────────────────────────────────────

def _format_creation_summary(data: dict) -> str:
    parts: list[str] = []

    name = str(data.get("name") or "").strip()
    if name:
        parts.append(name)

    tracking_type = data.get("tracking_type")
    if tracking_type:
        parts.append(_label_tracking_type(str(tracking_type)))

    unit = str(data.get("primary_unit") or "").strip()
    if unit:
        parts.append(unit)

    goal_type = data.get("goal_type")
    if goal_type:
        parts.append(_label_goal_type(str(goal_type), data.get("goal_target")))

    quick_values = data.get("quick_add_values") or []
    if quick_values:
        parts.append("/".join(str(value) for value in quick_values))

    return " | ".join(parts)


def _label_tracking_type(value: str) -> str:
    return {"boolean": "факт", "number": "число", "duration": "время"}.get(value, value)


def _label_goal_type(value: str, target: object | None = None) -> str:
    if value == "daily":
        return "каждый день"
    if value == "weekly_count":
        return f"{target} {_count_word(target)} в неделю" if target else "N раз в неделю"
    if value == "monthly_count":
        return f"{target} {_count_word(target)} в месяц" if target else "N раз в месяц"
    if value == "optional":
        return "без регулярности"
    return value


def _count_word(value: object) -> str:
    try:
        number = abs(int(value))
    except (TypeError, ValueError):
        return "раз"
    if number % 100 in {11, 12, 13, 14}:
        return "раз"
    if number % 10 in {2, 3, 4}:
        return "раза"
    return "раз"


def _parse_tracking_type(value: str) -> str | None:
    normalized = value.strip().lower()
    if normalized in {"факт", "boolean", "готово", "да/нет"}:
        return "boolean"
    if normalized in {"число", "number", "значение"}:
        return "number"
    if normalized in {"время", "duration", "минуты"}:
        return "duration"
    return None


def _parse_goal_type(value: str) -> str | None:
    normalized = value.strip().lower()
    if normalized in {"каждый день", "daily"}:
        return "daily"
    if normalized in {"n раз в неделю", "раз в неделю", "weekly_count", "неделя"}:
        return "weekly_count"
    if normalized in {"n раз в месяц", "раз в месяц", "monthly_count", "месяц"}:
        return "monthly_count"
    if normalized in {"без строгой регулярности", "без регулярности", "optional"}:
        return "optional"
    return None


def _parse_quick_add_values(value: str) -> list[int]:
    result: list[int] = []
    for part in re.split(r"[\s,/]+", value.strip()):
        if not part:
            continue
        try:
            result.append(int(part))
        except ValueError:
            return []
    return result


# ─── Работа с сообщениями ─────────────────────────────────────────────────────

async def _edit_creation_prompt(
    message: Message,
    state: FSMContext,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    data = await state.get_data()
    rendered = Settings.page(
        "Привычки", "Создание",
        body=HabitMessages.creation_prompt(text, _format_creation_summary(data)),
    )
    chat_id = data.get("creation_message_chat_id")
    message_id = data.get("creation_message_id")
    if chat_id and message_id:
        try:
            await message.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=rendered,
                reply_markup=reply_markup,
            )
            return
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return

    sent = await message.answer(rendered, reply_markup=reply_markup)
    await state.update_data(
        creation_message_chat_id=sent.chat.id,
        creation_message_id=sent.message_id,
    )


async def _delete_user_input(message: Message) -> None:
    try:
        await message.delete()
    except TelegramAPIError:
        pass
