from aiogram.fsm.state import State, StatesGroup


class TaskEditStates(StatesGroup):
    waiting_title = State()
    waiting_description = State()
    waiting_voice_description_confirmation = State()
    waiting_due_date = State()
    waiting_ai_apply = State()
