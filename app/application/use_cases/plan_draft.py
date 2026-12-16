from __future__ import annotations

from datetime import date

from app import messages
from app.application.use_cases.prepare_plan import PreparePlanUseCase, weekday_label
from app.domain.entities.day_plan import DayPlan
from app.domain.entities.plan_draft import PlanDraft
from app.infrastructure.database.repositories.day_plan_repo import DayPlanRepo
from app.infrastructure.database.repositories.plan_draft_repo import PlanDraftRepo


class PlanDraftUseCase:
    def __init__(
        self,
        draft_repo: PlanDraftRepo,
        prepare_plan: PreparePlanUseCase,
        day_plan_repo: DayPlanRepo,
    ) -> None:
        self._draft_repo = draft_repo
        self._prepare_plan = prepare_plan
        self._day_plan_repo = day_plan_repo

    async def start(self, user_id: int, plan_date: date, chat_id: int) -> PlanDraft:
        existing = await self._draft_repo.get_active_for_date(user_id, plan_date)
        if existing is not None:
            return existing
        return await self._draft_repo.create_waiting(
            user_id=user_id,
            plan_date=plan_date,
            day_label=weekday_label(plan_date),
            chat_id=chat_id,
        )

    async def submit(
        self,
        user_id: int,
        plan_date: date,
        chat_id: int,
        source_message_id: int | None,
        raw_plan: str,
    ) -> PlanDraft:
        draft = await self._draft_repo.get_active_for_date(user_id, plan_date)
        if draft is None:
            draft = await self.start(user_id, plan_date, chat_id)
        return await self._prepare_submission(
            draft=draft,
            source_message_id=source_message_id,
            raw_plan=raw_plan,
        )

    async def refresh_from_edit(
        self,
        user_id: int,
        chat_id: int,
        source_message_id: int | None,
        raw_plan: str,
    ) -> PlanDraft | None:
        draft = await self._draft_repo.get_by_source_message(
            user_id, chat_id, source_message_id
        )
        if draft is None:
            return None
        return await self._prepare_submission(
            draft=draft,
            source_message_id=source_message_id,
            raw_plan=raw_plan,
        )

    async def confirm(
        self, user_id: int, draft_id: int, revision: int
    ) -> tuple[PlanDraft, DayPlan] | None:
        draft = await self._draft_repo.claim_for_confirmation(
            user_id, draft_id, revision
        )
        if draft is None:
            return None
        plan = await self._day_plan_repo.save_plan(
            DayPlan(
                user_id=draft.user_id,
                plan_date=draft.plan_date,
                day_label=draft.day_label,
                blocks=draft.blocks,
            )
        )
        await self._draft_repo.delete(user_id=user_id, draft_id=draft_id)
        return draft, plan

    async def cancel(self, user_id: int, draft_id: int) -> PlanDraft | None:
        return await self._draft_repo.delete(user_id=user_id, draft_id=draft_id)

    async def _prepare_submission(
        self, draft: PlanDraft, source_message_id: int | None, raw_plan: str
    ) -> PlanDraft:
        prepared = await self._prepare_plan.execute(
            draft.user_id, raw_plan, draft.plan_date
        )
        draft.status = "awaiting_confirmation"
        draft.raw_plan = raw_plan
        draft.source_message_id = source_message_id
        draft.day_label = prepared.day_label
        draft.blocks = prepared.blocks
        draft.validation_error = (
            None if prepared.all_items() else messages.Plan.DRAFT_EMPTY
        )
        return await self._draft_repo.save_submission(draft)
