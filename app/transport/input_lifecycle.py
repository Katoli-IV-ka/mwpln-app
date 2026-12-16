from __future__ import annotations

from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

INPUT_PROMPT_CHAT_ID = "input_prompt_chat_id"
INPUT_PROMPT_MESSAGE_ID = "input_prompt_message_id"
INPUT_ORIGIN_CHAT_ID = "input_origin_chat_id"
INPUT_ORIGIN_MESSAGE_ID = "input_origin_message_id"


def input_keyboard(keyboard: InlineKeyboardMarkup | None = None) -> InlineKeyboardMarkup:
    rows = list(keyboard.inline_keyboard) if keyboard else []
    rows.append([InlineKeyboardButton(text="Назад", callback_data="input:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def begin_input(
    origin: Message,
    state: FSMContext,
    target: State,
    prompt: str,
    keyboard: InlineKeyboardMarkup | None = None,
    **data: Any,
) -> Message:
    """Keep the current screen and send an independently cancellable question."""
    await state.set_state(target)
    if data:
        await state.update_data(**data)
    sent = await origin.answer(prompt, reply_markup=input_keyboard(keyboard))
    await state.update_data(
        **{
            INPUT_ORIGIN_CHAT_ID: origin.chat.id,
            INPUT_ORIGIN_MESSAGE_ID: origin.message_id,
            INPUT_PROMPT_CHAT_ID: sent.chat.id,
            INPUT_PROMPT_MESSAGE_ID: sent.message_id,
        }
    )
    return sent


async def delete_input_prompt(bot: Bot, state: FSMContext) -> None:
    data = await state.get_data()
    chat_id = data.get(INPUT_PROMPT_CHAT_ID)
    message_id = data.get(INPUT_PROMPT_MESSAGE_ID)
    if chat_id is None or message_id is None:
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except TelegramAPIError:
        pass


async def finish_input(bot: Bot, state: FSMContext) -> dict[str, Any]:
    data = await state.get_data()
    await delete_input_prompt(bot, state)
    await state.clear()
    return data


async def cancel_input(bot: Bot, state: FSMContext) -> None:
    await delete_input_prompt(bot, state)
    await state.clear()
