from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def rows_of(
    buttons: list[InlineKeyboardButton], width: int
) -> list[list[InlineKeyboardButton]]:
    return [buttons[index:index + width] for index in range(0, len(buttons), width)]


def with_parent_back(
    rows: list[list[InlineKeyboardButton]], callback_data: str
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        *rows,
        [InlineKeyboardButton(text="Назад", callback_data=callback_data)],
    ])
