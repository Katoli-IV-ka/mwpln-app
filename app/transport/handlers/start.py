from __future__ import annotations

from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.infrastructure.database.repositories.user_repo import UserRepo
from app.messages import Start
from app.transport.handlers.mini_app import app_button

router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message, user_repo: UserRepo, mini_app_url: str = "") -> None:
    if message.from_user:
        await user_repo.get_or_create(
            message.from_user.id, message.from_user.username
        )
    buttons = [[InlineKeyboardButton(text="⚙️ Настройки", callback_data="profile_open")]]
    if mini_app_url:
        buttons.insert(0, [app_button(mini_app_url)])
    await message.answer(Start.WELCOME, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
