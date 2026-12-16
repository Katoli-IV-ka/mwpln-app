from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from sqlalchemy import text


def app_button(url):
    return InlineKeyboardButton(text="Открыть планировщик", web_app=WebAppInfo(url=url))


def create_router(url):
    router = Router()

    if url:
        @router.message(Command("app"))
        async def open_app(message: Message):
            await message.answer("Планировщик", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[app_button(url)]]))

    @router.message(Command("week"))
    async def week_goal(message: Message, command: CommandObject, profile_repo, db_session):
        user = message.from_user.id
        profile = await profile_repo.get_or_create(user)
        today = datetime.now(ZoneInfo(profile.timezone)).date()
        week = today - timedelta(days=today.weekday())
        params = {"user": user, "week": week}
        if command.args:
            goal = command.args.strip()
            if len(goal) > 1000:
                await message.answer("Цель может содержать до 1000 символов.")
                return
            await db_session.execute(text("""
                INSERT INTO assistant.week_goals (user_id, week_start, goal) VALUES (:user, :week, :goal)
                ON CONFLICT (user_id, week_start) DO UPDATE SET goal = excluded.goal
            """), {**params, "goal": goal})
        result = await db_session.execute(text("""
            SELECT goal FROM assistant.week_goals WHERE user_id = :user AND week_start = :week
        """), params)
        goal = result.scalar_one_or_none()
        await message.answer(goal or "Укажи цель командой /week и текст цели.", parse_mode=None)

    return router
