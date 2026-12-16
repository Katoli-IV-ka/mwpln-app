from aiogram import F, Router
from aiogram.types import Message

from app.messages import Common

router = Router()


@router.message(F.text.startswith("/"))
async def on_unknown_command(message: Message) -> None:
    await message.answer(Common.UNKNOWN_COMMAND)
