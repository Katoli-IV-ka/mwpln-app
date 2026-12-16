from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.day_plan import PlanBlock, PlanItem
from app.domain.entities.plan_draft import PlanDraft
from app.infrastructure.database.models import PlanDraft as PlanDraftORM


class PlanDraftRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_waiting(
        self, user_id: int, plan_date: date, day_label: str, chat_id: int
    ) -> PlanDraft:
        orm = PlanDraftORM(
            user_id=user_id,
            plan_date=plan_date,
            day_label=day_label,
            chat_id=chat_id,
            status="awaiting_input",
            blocks_json=[],
            revision=0,
        )
        self._session.add(orm)
        await self._session.flush()
        return self._to_domain(orm)

    async def get_active_for_date(
        self, user_id: int, plan_date: date
    ) -> PlanDraft | None:
        stmt = select(PlanDraftORM).where(
            PlanDraftORM.user_id == user_id,
            PlanDraftORM.plan_date == plan_date,
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def get_by_id(self, user_id: int, draft_id: int) -> PlanDraft | None:
        stmt = select(PlanDraftORM).where(
            PlanDraftORM.id == draft_id,
            PlanDraftORM.user_id == user_id,
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def get_waiting_input(self, user_id: int, chat_id: int) -> PlanDraft | None:
        stmt = select(PlanDraftORM).where(
            PlanDraftORM.user_id == user_id,
            PlanDraftORM.chat_id == chat_id,
            PlanDraftORM.status == "awaiting_input",
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def get_by_source_message(
        self, user_id: int, chat_id: int, source_message_id: int
    ) -> PlanDraft | None:
        stmt = select(PlanDraftORM).where(
            PlanDraftORM.user_id == user_id,
            PlanDraftORM.chat_id == chat_id,
            PlanDraftORM.source_message_id == source_message_id,
            PlanDraftORM.status == "awaiting_confirmation",
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def save_submission(self, draft: PlanDraft) -> PlanDraft:
        if draft.id is None:
            raise ValueError("Cannot save a draft without id")
        orm = await self._session.get(PlanDraftORM, draft.id)
        if orm is None or orm.user_id != draft.user_id:
            raise ValueError("Plan draft was not found")
        orm.day_label = draft.day_label
        orm.chat_id = draft.chat_id
        orm.status = draft.status
        orm.raw_plan = draft.raw_plan
        orm.source_message_id = draft.source_message_id
        orm.preview_message_id = draft.preview_message_id
        orm.revision += 1
        orm.blocks_json = _blocks_to_json(draft.blocks)
        orm.validation_error = draft.validation_error
        await self._session.flush()
        return self._to_domain(orm)

    async def set_preview_message_id(
        self, user_id: int, draft_id: int, message_id: int
    ) -> PlanDraft | None:
        orm = await self._session.get(PlanDraftORM, draft_id)
        if orm is None or orm.user_id != user_id:
            return None
        orm.preview_message_id = message_id
        await self._session.flush()
        return self._to_domain(orm)

    async def claim_for_confirmation(
        self, user_id: int, draft_id: int, revision: int
    ) -> PlanDraft | None:
        stmt = (
            select(PlanDraftORM)
            .where(
                PlanDraftORM.id == draft_id,
                PlanDraftORM.user_id == user_id,
                PlanDraftORM.status == "awaiting_confirmation",
                PlanDraftORM.revision == revision,
                PlanDraftORM.validation_error.is_(None),
            )
            .with_for_update()
        )
        orm = (await self._session.execute(stmt)).scalar_one_or_none()
        return self._to_domain(orm) if orm else None

    async def delete(self, user_id: int, draft_id: int) -> PlanDraft | None:
        orm = await self._session.get(PlanDraftORM, draft_id)
        if orm is None or orm.user_id != user_id:
            return None
        draft = self._to_domain(orm)
        await self._session.delete(orm)
        await self._session.flush()
        return draft

    @staticmethod
    def _to_domain(orm: PlanDraftORM) -> PlanDraft:
        return PlanDraft(
            id=orm.id,
            user_id=orm.user_id,
            plan_date=orm.plan_date,
            day_label=orm.day_label,
            chat_id=orm.chat_id,
            status=orm.status,
            raw_plan=orm.raw_plan,
            source_message_id=orm.source_message_id,
            preview_message_id=orm.preview_message_id,
            revision=orm.revision,
            blocks=_blocks_from_json(orm.blocks_json or []),
            validation_error=orm.validation_error,
        )


def _blocks_to_json(blocks: list[PlanBlock]) -> list[dict]:
    return [
        {
            "name": block.name,
            "time_label": block.time_label,
            "position": position,
            "items": [
                {
                    "text": item.text,
                    "task_id": item.task_id,
                    "is_completed": item.is_completed,
                    "position": item_position,
                    "kind": item.kind,
                    "number": item.number,
                    "sub_items": list(item.sub_items),
                }
                for item_position, item in enumerate(block.items)
            ],
        }
        for position, block in enumerate(blocks)
    ]


def _blocks_from_json(blocks: list[dict]) -> list[PlanBlock]:
    return [
        PlanBlock(
            name=block["name"],
            time_label=block.get("time_label"),
            position=block.get("position", block_position),
            items=[
                PlanItem(
                    text=item["text"],
                    task_id=item.get("task_id"),
                    is_completed=bool(item.get("is_completed", False)),
                    position=item.get("position", item_position),
                    kind=item.get("kind", "main"),
                    number=item["number"],
                    sub_items=list(item.get("sub_items", [])),
                )
                for item_position, item in enumerate(block.get("items", []))
            ],
        )
        for block_position, block in enumerate(blocks)
    ]
