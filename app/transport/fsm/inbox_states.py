from aiogram.fsm.state import State, StatesGroup


class InboxStates(StatesGroup):
    waiting_task_text = State()
    waiting_note_text = State()
    waiting_reminder_datetime = State()
