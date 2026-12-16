from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class SetupStates(StatesGroup):
    waiting_notion_token = State()
    waiting_notion_link = State()
    waiting_title_field = State()
    waiting_status_field = State()
    waiting_done_values = State()
    waiting_date_field = State()
    waiting_project_field = State()
    waiting_description_field = State()
    waiting_mapping_confirmation = State()
    waiting_project_mapping = State()
    waiting_project_mapping_apply = State()
    waiting_notion_backfill_decision = State()
