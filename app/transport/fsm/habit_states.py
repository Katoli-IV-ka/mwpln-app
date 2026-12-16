from aiogram.fsm.state import State, StatesGroup


class HabitCreateStates(StatesGroup):
    waiting_name = State()
    waiting_tracking_type = State()
    waiting_primary_unit = State()
    waiting_goal_type = State()
    waiting_goal_target = State()
    waiting_quick_add_values = State()
