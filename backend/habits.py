"""Sync habit settings and daily completion between Telegram sessions."""
import json
from datetime import date
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .auth import owner
from . import shared_planner as shared

router = APIRouter(prefix="/api/habits", tags=["habits"])
Owner = Annotated[int, Depends(owner)]
Version = Annotated[int, Header(ge=0, alias="X-Habit-Version")]
ID_PATTERN = r"^[a-zA-Z0-9_-]{1,64}$"
HabitID = Annotated[str, Path(pattern=ID_PATTERN)]

habits = sa.Table(
    "habits", sa.MetaData(),
    sa.Column("owner", sa.BigInteger, primary_key=True, autoincrement=False),
    sa.Column("id", sa.String(64), primary_key=True),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("settings", sa.JSON(none_as_null=True)),
    sa.Column("marks", sa.JSON, nullable=False),
)


class Habit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    weeklyCount: int = Field(ge=1, le=7)
    goal: str = Field(default="", max_length=128)
    unit: str = Field(default="", max_length=40)
    countSets: bool = False


class LegacyHabit(Habit):
    id: str = Field(pattern=ID_PATTERN)
    completed: bool = False


class ImportBatch(BaseModel):
    day: date
    items: list[LegacyHabit] = Field(max_length=100)


class Mark(BaseModel):
    completed: Annotated[bool, Field(strict=True)]


def present(row):
    return {**row.settings, "id": row.id, "version": row.version, "marks": row.marks}


def filter_key(user, key):
    return (habits.c.owner == user) & (habits.c.id == key)


def insert_if_missing(conn, user, key, settings, marks):
    insert = pg_insert if conn.dialect.name == "postgresql" else sqlite_insert
    statement = insert(habits).values(owner=user, id=key, version=1, settings=settings, marks=marks)
    return conn.execute(statement.on_conflict_do_nothing(index_elements=["owner", "id"])).rowcount


def begin_write(conn):
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def lock_habit(conn, key):
    row = conn.execute(sa.select(habits).where(key).with_for_update()).one_or_none()
    if row is None or row.settings is None:
        raise HTTPException(404, "Привычка удалена или недоступна")
    return row


def version_conflict():
    return HTTPException(409, "Привычка изменилась на другом устройстве. Откройте её заново.")


@router.get("")
def read(request: Request, user: Owner):
    if request.app.state.assistant is not None:
        with request.app.state.engine.begin() as conn:
            shared.ensure_user(conn, user)
            return [shared.present_habit(conn, user, row)
                    for row in shared.habit_rows(conn, user).all()]
    query = sa.select(habits).where(habits.c.owner == user, habits.c.settings.is_not(None)).order_by(habits.c.id)
    with request.app.state.engine.connect() as conn:
        return [present(row) for row in conn.execute(query)]


@router.post("/import")
def import_legacy(request: Request, payload: ImportBatch, user: Owner):
    if request.app.state.assistant is not None:
        with request.app.state.engine.begin() as conn:
            shared.ensure_user(conn, user)
            for item in sorted(payload.items, key=lambda item: item.id):
                settings = item.model_dump(exclude={"id", "completed"})
                habit_id = shared.insert_habit(conn, user, item.id, settings)
                if habit_id and item.completed:
                    shared.set_mark(conn, user, habit_id, payload.day, True)
        return {"ok": True}
    with request.app.state.engine.begin() as conn:
        begin_write(conn)
        # A deterministic order avoids deadlocks when two devices import overlapping lists.
        for item in sorted(payload.items, key=lambda value: value.id):
            marks = {payload.day.isoformat(): True} if item.completed else {}
            insert_if_missing(conn, user, item.id, item.model_dump(exclude={"id", "completed"}), marks)
    return {"ok": True}


@router.put("/{key}")
def save(request: Request, key: HabitID, payload: Habit, user: Owner, version: Version):
    settings = payload.model_dump()
    if request.app.state.assistant is not None:
        with request.app.state.engine.begin() as conn:
            shared.ensure_user(conn, user)
            if version == 0:
                shared.insert_habit(conn, user, key, settings)
            row = shared.habit_or_404(conn, user, key)
            result = shared.present_habit(conn, user, row)
            if all(settings[k] == result[k] for k in settings):
                return result
            if row.version != version:
                raise version_conflict()
            goal = row.goal_target
            if row.tracking_type != "boolean":
                raw_goal = settings["goal"]
                if raw_goal and (not raw_goal.isdecimal() or not 0 < int(raw_goal) <= 2147483647):
                    raise HTTPException(422, "Укажите числовую цель")
                goal = int(raw_goal) if raw_goal else None
            updated = shared.rows(conn, """
                UPDATE assistant.habits SET name = :name, mini_app = CAST(:settings AS jsonb),
                    primary_unit = :unit, goal_target = :goal,
                    tracking_mode = :mode, updated_at = now()
                WHERE user_id = :user AND id = :id RETURNING *
            """, user=user, id=row.id, name=payload.name, unit=payload.unit[:32] or None,
                goal=goal, settings=json.dumps(settings),
                mode="daily_accumulator" if payload.countSets and row.tracking_type != "boolean"
                else "single_entry").one()
            return shared.present_habit(conn, user, updated)
    with request.app.state.engine.begin() as conn:
        begin_write(conn)
        condition = filter_key(user, key)
        if version == 0:
            insert_if_missing(conn, user, key, settings, {})
        row = lock_habit(conn, condition)
        if row.settings == settings:
            return present(row)
        if row.version != version:
            raise version_conflict()
        statement = habits.update().where(condition).values(settings=settings, version=version + 1)
        return present(conn.execute(statement.returning(habits)).one())


@router.put("/{key}/marks/{day}")
def mark(request: Request, key: HabitID, day: date, payload: Mark, user: Owner):
    if request.app.state.assistant is not None:
        with request.app.state.engine.begin() as conn:
            shared.ensure_user(conn, user)
            row = shared.habit_or_404(conn, user, key)
            shared.set_mark(conn, user, row.id, day, payload.completed)
            return shared.present_habit(conn, user, row)
    with request.app.state.engine.begin() as conn:
        begin_write(conn)
        condition = filter_key(user, key)
        row = lock_habit(conn, condition)
        marks = dict(row.marks)
        if payload.completed:
            marks[day.isoformat()] = True
        else:
            marks.pop(day.isoformat(), None)
        conn.execute(habits.update().where(condition).values(marks=marks))
        return {**present(row), "marks": marks}


@router.delete("/{key}")
def delete(request: Request, key: HabitID, user: Owner, version: Version):
    if request.app.state.assistant is not None:
        with request.app.state.engine.begin() as conn:
            shared.ensure_user(conn, user)
            row = shared.habit_or_404(conn, user, key)
            if row.version != version:
                raise version_conflict()
            shared.rows(conn, """
                UPDATE assistant.habits SET status = 'archived'
                WHERE user_id = :user AND id = :id RETURNING id
            """, user=user, id=row.id)
        return {"ok": True}
    with request.app.state.engine.begin() as conn:
        begin_write(conn)
        condition = filter_key(user, key)
        row = lock_habit(conn, condition)
        if row.version != version:
            raise version_conflict()
        conn.execute(habits.update().where(condition).values(settings=None, marks={}, version=version + 1))
        return {"ok": True}
