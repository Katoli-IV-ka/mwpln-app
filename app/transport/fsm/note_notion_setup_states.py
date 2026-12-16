from aiogram.fsm.state import State, StatesGroup


class NoteNotionSetupStates(StatesGroup):
    waiting_token = State()
    waiting_link = State()
    waiting_title = State()
    waiting_content = State()
