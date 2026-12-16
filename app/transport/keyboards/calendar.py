from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

_MONTHS_RU = (
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)
_IGNORE = "calendar_ignore"


def build_month_keyboard(
    year: int,
    month: int,
    *,
    day_callback: Callable[[date], str],
    previous_callback: str,
    next_callback: str,
    clear_callback: str,
    back_callback: str,
) -> InlineKeyboardMarkup:
    """Build a Monday-first month selector using callbacks supplied by its owner."""
    weeks = calendar.Calendar(firstweekday=calendar.MONDAY).monthdatescalendar(year, month)
    rows = [
        [
            InlineKeyboardButton(text="‹", callback_data=previous_callback),
            InlineKeyboardButton(text=f"{_MONTHS_RU[month]} {year}", callback_data=_IGNORE),
            InlineKeyboardButton(text="›", callback_data=next_callback),
        ],
    ]
    for week in weeks:
        rows.append([
            InlineKeyboardButton(
                text=str(day.day) if day.month == month else "·",
                callback_data=day_callback(day) if day.month == month else _IGNORE,
            )
            for day in week
        ])
    rows.append([
        InlineKeyboardButton(text="Без даты", callback_data=clear_callback),
        InlineKeyboardButton(text="Назад", callback_data=back_callback),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)
