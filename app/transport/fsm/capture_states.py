from aiogram.fsm.state import State, StatesGroup


class CaptureStates(StatesGroup):
    # Показан предпросмотр, ждём нажатия кнопки. Черновик лежит в FSM-данных.
    preview = State()
    # Задан уточняющий вопрос, ждём текстового ответа.
    waiting_clarification = State()
    # Показано финальное подтверждение переформулированной задачи.
    confirming = State()
