from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.habit import Habit, HabitDashboard, HabitLog
from app.infrastructure.database.models import (
    Habit as HabitORM,
    HabitDashboard as HabitDashboardORM,
    HabitLog as HabitLogORM,
)


class HabitRepo:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_habit(self, habit: Habit) -> Habit:
        orm_habit = HabitORM(
            user_id=habit.user_id,
            name=habit.name,
            emoji=habit.emoji,
            status=habit.status,
            tracking_type=habit.tracking_type,
            tracking_mode=habit.tracking_mode,
            primary_metric_name=habit.primary_metric_name,
            primary_unit=habit.primary_unit,
            goal_type=habit.goal_type,
            goal_target=habit.goal_target,
            config=habit.config,
        )
        self._session.add(orm_habit)
        await self._session.flush()
        return self._orm_to_domain_habit(orm_habit)

    async def list_active(self, user_id: int) -> list[Habit]:
        stmt = (
            select(HabitORM)
            .where(HabitORM.user_id == user_id, HabitORM.status == "active")
            .order_by(HabitORM.id)
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain_habit(item) for item in result.scalars().all()]

    async def list_manageable(self, user_id: int) -> list[Habit]:
        stmt = (
            select(HabitORM)
            .where(HabitORM.user_id == user_id, HabitORM.status.in_(("active", "disabled")))
            .order_by(HabitORM.id)
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain_habit(item) for item in result.scalars().all()]

    async def set_status(self, user_id: int, habit_id: int, status: str) -> Habit | None:
        if status not in {"active", "disabled", "archived"}:
            raise ValueError(f"Unsupported habit status: {status}")
        orm_habit = await self._get_orm_habit(user_id, habit_id)
        if orm_habit is None:
            return None
        orm_habit.status = status
        await self._session.flush()
        return self._orm_to_domain_habit(orm_habit)

    async def update_habit(self, user_id: int, habit_id: int, habit: Habit) -> Habit | None:
        orm_habit = await self._get_orm_habit(user_id, habit_id)
        if orm_habit is None:
            return None
        for field in ("name", "emoji", "tracking_type", "tracking_mode", "primary_metric_name", "primary_unit", "goal_type", "goal_target", "config"):
            setattr(orm_habit, field, getattr(habit, field))
        await self._session.flush()
        return self._orm_to_domain_habit(orm_habit)

    async def archive_habit(self, user_id: int, habit_id: int) -> None:
        await self.set_status(user_id, habit_id, "archived")

    async def get_habit(self, user_id: int, habit_id: int) -> Habit | None:
        orm_habit = await self._get_orm_habit(user_id, habit_id)
        if not orm_habit:
            return None
        return self._orm_to_domain_habit(orm_habit)

    async def get_or_create_log(
        self,
        user_id: int,
        habit: Habit,
        log_date: date,
    ) -> HabitLog:
        stmt = select(HabitLogORM).where(
            HabitLogORM.user_id == user_id,
            HabitLogORM.habit_id == habit.id,
            HabitLogORM.log_date == log_date,
        )
        result = await self._session.execute(stmt)
        orm_log = result.scalar_one_or_none()
        if orm_log:
            return self._orm_to_domain_log(orm_log)

        if habit.id is None:
            raise ValueError("Cannot create log for habit without id")

        orm_log = HabitLogORM(
            user_id=user_id,
            habit_id=habit.id,
            log_date=log_date,
            status="in_progress",
            primary_unit=habit.primary_unit,
        )
        self._session.add(orm_log)
        await self._session.flush()
        return self._orm_to_domain_log(orm_log)

    async def save_log(self, log: HabitLog) -> HabitLog:
        orm_log = await self._session.get(HabitLogORM, log.id) if log.id else None
        if orm_log is None:
            orm_log = HabitLogORM(
                user_id=log.user_id,
                habit_id=log.habit_id,
                log_date=log.log_date,
            )
            self._session.add(orm_log)

        orm_log.status = log.status
        orm_log.primary_value = log.primary_value
        orm_log.primary_unit = log.primary_unit
        orm_log.text_value = log.text_value
        await self._session.flush()
        return self._orm_to_domain_log(orm_log)

    async def delete_log(self, log: HabitLog) -> None:
        if log.id is None:
            return
        orm_log = await self._session.get(HabitLogORM, log.id)
        if orm_log is not None:
            await self._session.delete(orm_log)
            await self._session.flush()

    async def list_logs_between(
        self,
        user_id: int,
        start_date: date,
        end_date: date,
    ) -> list[HabitLog]:
        stmt = (
            select(HabitLogORM)
            .where(
                HabitLogORM.user_id == user_id,
                HabitLogORM.log_date >= start_date,
                HabitLogORM.log_date <= end_date,
            )
            .order_by(HabitLogORM.log_date, HabitLogORM.habit_id)
        )
        result = await self._session.execute(stmt)
        return [self._orm_to_domain_log(item) for item in result.scalars().all()]

    async def get_dashboard(
        self,
        user_id: int,
        dashboard_date: date,
    ) -> HabitDashboard | None:
        stmt = select(HabitDashboardORM).where(
            HabitDashboardORM.user_id == user_id,
            HabitDashboardORM.dashboard_date == dashboard_date,
        )
        result = await self._session.execute(stmt)
        orm_dashboard = result.scalar_one_or_none()
        if not orm_dashboard:
            return None
        return self._orm_to_domain_dashboard(orm_dashboard)

    async def save_dashboard(self, dashboard: HabitDashboard) -> HabitDashboard:
        stmt = select(HabitDashboardORM).where(
            HabitDashboardORM.user_id == dashboard.user_id,
            HabitDashboardORM.dashboard_date == dashboard.dashboard_date,
        )
        result = await self._session.execute(stmt)
        orm_dashboard = result.scalar_one_or_none()
        if orm_dashboard is None:
            orm_dashboard = HabitDashboardORM(
                user_id=dashboard.user_id,
                dashboard_date=dashboard.dashboard_date,
                chat_id=dashboard.chat_id,
                message_id=dashboard.message_id,
            )
            self._session.add(orm_dashboard)
        else:
            orm_dashboard.chat_id = dashboard.chat_id
            orm_dashboard.message_id = dashboard.message_id

        await self._session.flush()
        return self._orm_to_domain_dashboard(orm_dashboard)

    async def _get_orm_habit(self, user_id: int, habit_id: int) -> HabitORM | None:
        stmt = select(HabitORM).where(
            HabitORM.user_id == user_id,
            HabitORM.id == habit_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    def _orm_to_domain_habit(self, orm_habit: HabitORM) -> Habit:
        return Habit(
            id=orm_habit.id,
            user_id=orm_habit.user_id,
            name=orm_habit.name,
            emoji=orm_habit.emoji,
            status=orm_habit.status,
            tracking_type=orm_habit.tracking_type,
            tracking_mode=orm_habit.tracking_mode,
            primary_metric_name=orm_habit.primary_metric_name,
            primary_unit=orm_habit.primary_unit,
            goal_type=orm_habit.goal_type,
            goal_target=orm_habit.goal_target,
            config=dict(orm_habit.config or {}),
        )

    def _orm_to_domain_log(self, orm_log: HabitLogORM) -> HabitLog:
        return HabitLog(
            id=orm_log.id,
            user_id=orm_log.user_id,
            habit_id=orm_log.habit_id,
            log_date=orm_log.log_date,
            status=orm_log.status,
            primary_value=orm_log.primary_value,
            primary_unit=orm_log.primary_unit,
            text_value=orm_log.text_value,
        )

    def _orm_to_domain_dashboard(self, orm_dashboard: HabitDashboardORM) -> HabitDashboard:
        return HabitDashboard(
            id=orm_dashboard.id,
            user_id=orm_dashboard.user_id,
            dashboard_date=orm_dashboard.dashboard_date,
            chat_id=orm_dashboard.chat_id,
            message_id=orm_dashboard.message_id,
        )
