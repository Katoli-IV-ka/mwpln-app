"""Move one task around a daily plan without replacing its editable fields."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from backend import shared_planner as shared
from . import repository


class DayMove(BaseModel):
    day: date
    task_id: UUID
    version: int = Field(ge=1)
    block: str = Field(max_length=160)
    before: UUID | None = None


def move(conn, user, payload: DayMove, *, integrated):
    key = str(payload.task_id)
    before = str(payload.before) if payload.before else None
    day = payload.day.isoformat()
    block = payload.block
    if integrated:
        shared.ensure_user(conn, user)
        if block and not shared.rows(conn, """
            SELECT name FROM assistant.block_templates
            WHERE user_id = :user AND day = :day AND name = :block FOR SHARE
        """, user=user, day=payload.day, block=block).first():
            raise repository.VersionConflict
        entries = shared.rows(conn, shared.TASKS + """
            AND t.due_date = :day
            ORDER BY t.id FOR UPDATE OF t
        """, user=user, day=payload.day).all()
        entries.reverse()
        ordered = [
            (row.id, row.homeBlock, row.version, row.dayOrder)
            for row in entries
        ]
    else:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        tasks = repository.tasks
        query = select(tasks).where(
            tasks.c.owner == user,
            tasks.c.date == day,
        ).order_by(tasks.c.seq).with_for_update()
        ordered = [
            (row.id, row.homeBlock, row.version, row.day_order)
            for row in reversed(conn.execute(query).all())
        ]

    indexed = {item[0]: item for item in ordered}
    current = indexed.get(key)
    if not current or current[2] != payload.version:
        raise repository.VersionConflict
    # A target row is the anchor. This also handles items displayed in the
    # main list because their former block no longer exists on the device.
    if before is not None and (before == key or before not in indexed
                               or (block and indexed[before][1] != block)):
        raise repository.VersionConflict
    group = [item for item in ordered if item[0] != key and
             (item[1] == block or (not block and before and item[1] == indexed[before][1]))]
    group.sort(key=lambda item: (item[3] is None, item[3] or 0))
    position = next((i for i, item in enumerate(group) if item[0] == before), len(group))
    group.insert(position, current)

    updated = []
    for rank, (item_id, item_block, _, previous_rank) in enumerate(group):
        block_value = block if item_id == key else item_block
        if (previous_rank, item_block) == (rank, block_value):
            continue
        if integrated:
            shared.rows(conn, """
                UPDATE assistant.tasks SET day_order = :rank, home_block = :block, version = version + 1
                WHERE user_id = :user AND web_id = CAST(:key AS uuid) RETURNING id
            """, user=user, key=item_id, rank=rank, block=block_value)
            row = shared.rows(conn, shared.TASKS + " AND t.web_id = CAST(:key AS uuid)",
                              user=user, key=item_id).one()
            updated.append(shared.present_task(row))
        else:
            statement = tasks.update().where(tasks.c.owner == user, tasks.c.id == item_id).values(
                day_order=rank, homeBlock=block_value, version=tasks.c.version + 1
            ).returning(tasks)
            updated.append(repository.present(conn.execute(statement).mappings().one()))
    return updated
