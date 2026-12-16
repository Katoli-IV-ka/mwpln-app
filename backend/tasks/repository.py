"""Task storage and optimistic concurrency. Each write owns one transaction."""
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from backend.catalog import lock_catalog
from .schema import Task

metadata = sa.MetaData()
tasks = sa.Table(
    "tasks", metadata,
    sa.Column("seq", sa.Integer, primary_key=True),
    sa.Column("owner", sa.BigInteger, nullable=False),
    sa.Column("id", sa.String(36), nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("description", sa.Text, nullable=False),
    sa.Column("project", sa.Text, nullable=False),
    sa.Column("date", sa.String(10), nullable=False),
    sa.Column("time", sa.String(5), nullable=False),
    sa.Column("timeEnd", sa.String(5), nullable=False),
    sa.Column("homeBlock", sa.Text, nullable=False),
    sa.Column("completed", sa.Boolean, nullable=False),
    sa.Column("completed_at", sa.Text),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("day_order", sa.Integer),
    sa.UniqueConstraint("owner", "id", name="uq_tasks_owner_id"),
    sa.Index("ix_tasks_owner_seq", "owner", "seq"),
)


class VersionConflict(Exception):
    pass


def present(row):
    result = {**{field: row[field] for field in Task.model_fields},
              "id": row["id"], "version": row["version"], "completedAt": row["completed_at"]}
    if row["day_order"] is not None:
        result["dayOrder"] = row["day_order"]
    return result


def list_tasks(engine, owner):
    query = sa.select(tasks).where(tasks.c.owner == owner).order_by(tasks.c.seq.desc())
    with engine.connect() as conn:
        return [present(row) for row in conn.execute(query).mappings()]


def delete_task(engine, owner, task_id, version):
    with engine.begin() as conn:
        result = conn.execute(sa.delete(tasks).where(
            tasks.c.owner == owner, tasks.c.id == task_id, tasks.c.version == version))
        if result.rowcount != 1:
            raise VersionConflict


def save_task(engine, owner, task_id, version, task):
    key = sa.and_(tasks.c.owner == owner, tasks.c.id == task_id)
    values = task.model_dump()
    now = datetime.now(timezone.utc).isoformat() if task.completed else None
    with engine.begin() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        if task.project:
            projects = lock_catalog(conn, owner)["projects"]
            if not any(p["id"] != "inbox" and p["name"] == task.project for p in projects):
                raise VersionConflict
        if version == 0:
            insert = pg_insert if conn.dialect.name == "postgresql" else sqlite_insert
            statement = insert(tasks).values(owner=owner, id=task_id, version=1, completed_at=now, **values)
            conn.execute(statement.on_conflict_do_nothing(index_elements=["owner", "id"]))
        current = conn.execute(sa.select(tasks).where(key).with_for_update()).mappings().one_or_none()
        if current and all(current[k] == v for k, v in values.items()):
            return present(current)
        if not current or current["version"] != version:
            raise VersionConflict
        stamp = (current["completed_at"] or now) if task.completed else None
        updated = {**values, "completed_at": stamp, "version": version + 1}
        if current["homeBlock"] != task.homeBlock or current["date"] != task.date:
            updated["day_order"] = None
        conn.execute(sa.update(tasks).where(key).values(**updated))
        return present({**current, **updated})
