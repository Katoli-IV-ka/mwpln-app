from aiogram.fsm.state import State, StatesGroup


class PlanStates(StatesGroup):
    waiting_plan_text = State()
