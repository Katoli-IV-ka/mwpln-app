from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.domain.entities.day_plan import DayPlan, PlanBlock, PlanItem
from app.infrastructure.database.models import (
    DayPlan as DayPlanORM,
    PlanBlock as PlanBlockORM,
    PlanItem as PlanItemORM,
    Task as TaskORM,
)


class DayPlanRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_plan(self, plan: DayPlan) -> DayPlan:
        orm_plan = DayPlanORM(
            user_id=plan.user_id,
            plan_date=plan.plan_date,
            day_label=plan.day_label,
            message_id=plan.message_id,
        )
        self._session.add(orm_plan)
        await self._session.flush()
        plan.id = orm_plan.id

        for block_pos, block in enumerate(plan.blocks):
            orm_block = PlanBlockORM(
                plan_id=orm_plan.id,
                name=block.name,
                time_label=block.time_label,
                position=block_pos,
            )
            self._session.add(orm_block)
            await self._session.flush()
            block.id = orm_block.id
            block.position = block_pos

            for item_pos, item in enumerate(block.items):
                orm_item = PlanItemORM(
                    block_id=orm_block.id,
                    text=item.text,
                    task_id=item.task_id,
                    is_completed=item.is_completed,
                    position=item_pos,
                    kind=item.kind,
                    number=item.number,
                    sub_items=item.sub_items,
                )
                self._session.add(orm_item)
                await self._session.flush()
                item.id = orm_item.id
                item.position = item_pos

        return plan

    async def update_message_id(self, plan_id: int, message_id: int) -> None:
        orm_plan = await self._session.get(DayPlanORM, plan_id)
        if orm_plan:
            orm_plan.message_id = message_id

    async def get_item_by_id(
        self, user_id: int, item_id: int
    ) -> Optional[PlanItem]:
        orm_item = await self._get_orm_item(user_id, item_id)
        if not orm_item:
            return None
        return self._item_to_domain(orm_item)

    async def mark_item_completed(self, user_id: int, item_id: int) -> None:
        orm_item = await self._get_orm_item(user_id, item_id)
        if orm_item:
            orm_item.is_completed = True

    async def toggle_item_completed(
        self, user_id: int, item_id: int
    ) -> Optional[PlanItem]:
        orm_item = await self._get_orm_item(user_id, item_id)
        if not orm_item:
            return None
        completed = orm_item.is_completed
        if orm_item.task_id:
            result = await self._session.execute(select(TaskORM.is_completed).where(
                TaskORM.id == orm_item.task_id, TaskORM.user_id == user_id, TaskORM.is_archived.is_(False)
            ))
            linked = result.scalar_one_or_none()
            if linked is not None:
                completed = linked
        orm_item.is_completed = not completed
        await self._session.flush()
        return self._item_to_domain(orm_item)

    async def get_plan_by_item_id(
        self, user_id: int, item_id: int
    ) -> Optional[DayPlan]:
        stmt = (
            select(DayPlanORM)
            .join(PlanBlockORM, PlanBlockORM.plan_id == DayPlanORM.id)
            .join(PlanItemORM, PlanItemORM.block_id == PlanBlockORM.id)
            .where(
                DayPlanORM.user_id == user_id,
                PlanItemORM.id == item_id,
            )
            .options(selectinload(DayPlanORM.blocks).selectinload(PlanBlockORM.items))
        )
        result = await self._session.execute(stmt)
        orm_plan = result.scalar_one_or_none()
        if not orm_plan:
            return None
        return await self._with_linked_completion(orm_plan)

    async def _get_orm_item(
        self, user_id: int, item_id: int
    ) -> Optional[PlanItemORM]:
        stmt = (
            select(PlanItemORM)
            .join(PlanBlockORM, PlanItemORM.block_id == PlanBlockORM.id)
            .join(DayPlanORM, PlanBlockORM.plan_id == DayPlanORM.id)
            .where(
                DayPlanORM.user_id == user_id,
                PlanItemORM.id == item_id,
            )
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    def _item_to_domain(orm_item: PlanItemORM) -> PlanItem:
        return PlanItem(
            id=orm_item.id,
            text=orm_item.text,
            task_id=orm_item.task_id,
            is_completed=orm_item.is_completed,
            position=orm_item.position,
            kind=orm_item.kind,
            number=orm_item.number,
            sub_items=orm_item.sub_items,
        )

    async def get_plan_for_date(
        self, user_id: int, plan_date: date
    ) -> Optional[DayPlan]:
        stmt = (
            select(DayPlanORM)
            .where(
                DayPlanORM.user_id == user_id,
                DayPlanORM.plan_date == plan_date,
            )
            .order_by(DayPlanORM.id.desc())
            .options(selectinload(DayPlanORM.blocks).selectinload(PlanBlockORM.items))
        )
        result = await self._session.execute(stmt)
        orm_plan = result.scalars().first()
        if not orm_plan:
            return None
        return await self._with_linked_completion(orm_plan)

    async def delete_plan(self, plan_id: int) -> bool:
        orm_plan = await self._session.get(DayPlanORM, plan_id)
        if orm_plan is None:
            return False
        await self._session.delete(orm_plan)
        await self._session.flush()
        return True

    async def _with_linked_completion(self, orm_plan: DayPlanORM) -> DayPlan:
        plan = self._orm_to_domain(orm_plan)
        linked = plan.linked_items()
        if linked:
            result = await self._session.execute(select(TaskORM.id, TaskORM.is_completed).where(
                TaskORM.id.in_({item.task_id for item in linked}),
                TaskORM.user_id == plan.user_id,
                TaskORM.is_archived.is_(False),
            ))
            states = dict(result.tuples().all())
            for item in linked:
                item.is_completed = states.get(item.task_id, item.is_completed)
        return plan

    def _orm_to_domain(self, orm_plan: DayPlanORM) -> DayPlan:
        blocks = [
            PlanBlock(
                id=block.id,
                name=block.name,
                time_label=block.time_label,
                position=block.position,
                items=[
                    PlanItem(
                        id=item.id,
                        text=item.text,
                        task_id=item.task_id,
                        is_completed=item.is_completed,
                        position=item.position,
                        kind=item.kind,
                        number=item.number,
                        sub_items=item.sub_items,
                    )
                    for item in block.items
                ],
            )
            for block in orm_plan.blocks
        ]
        return DayPlan(
            id=orm_plan.id,
            user_id=orm_plan.user_id,
            plan_date=orm_plan.plan_date,
            day_label=orm_plan.day_label,
            message_id=orm_plan.message_id,
            blocks=blocks,
        )
