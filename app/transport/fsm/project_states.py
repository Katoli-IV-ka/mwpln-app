from aiogram.fsm.state import State, StatesGroup


class ProjectEditStates(StatesGroup):
    waiting_new_name = State()
    waiting_rename = State()
    waiting_emoji = State()
