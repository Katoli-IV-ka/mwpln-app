from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from app.transport.input_lifecycle import cancel_input

router = Router()


@router.callback_query(F.data == "input:back")
async def on_input_back(callback: CallbackQuery, state: FSMContext) -> None:
    await cancel_input(callback.bot, state)
    await callback.answer()
