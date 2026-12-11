"""Sync habit settings and daily completion between Telegram sessions."""
from datetime import date
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .auth import owner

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
    query = sa.select(habits).where(habits.c.owner == user, habits.c.settings.is_not(None)).order_by(habits.c.id)
    with request.app.state.engine.connect() as conn:
        return [present(row) for row in conn.execute(query)]


@router.post("/import")
def import_legacy(request: Request, payload: ImportBatch, user: Owner):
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
    with request.app.state.engine.begin() as conn:
        begin_write(conn)
        condition = filter_key(user, key)
        row = lock_habit(conn, condition)
        if row.version != version:
            raise version_conflict()
        conn.execute(habits.update().where(condition).values(settings=None, marks={}, version=version + 1))
        return {"ok": True}
