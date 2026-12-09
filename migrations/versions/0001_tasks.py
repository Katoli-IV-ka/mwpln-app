"""Create relational task storage and carry over the original SQLite records."""
import json

from alembic import op
import sqlalchemy as sa

revision = "0001_tasks"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    schema = "planner" if conn.dialect.name == "postgresql" else None
    old = schema is None and sa.inspect(conn).has_table("tasks")
    if old:
        columns = {column["name"] for column in sa.inspect(conn).get_columns("tasks")}
        if columns != {"owner", "id", "payload", "version", "completed_at"}:
            raise RuntimeError("Unexpected SQLite schema; review before migration")
        op.rename_table("tasks", "tasks_legacy")
    table = op.create_table(
        "tasks", sa.Column("seq", sa.Integer, primary_key=True),
        sa.Column("owner", sa.BigInteger, nullable=False), sa.Column("id", sa.String(36), nullable=False),
        sa.Column("text", sa.Text, nullable=False), sa.Column("description", sa.Text, nullable=False),
        sa.Column("project", sa.Text, nullable=False), sa.Column("date", sa.String(10), nullable=False),
        sa.Column("time", sa.String(5), nullable=False), sa.Column("timeEnd", sa.String(5), nullable=False),
        sa.Column("homeBlock", sa.Text, nullable=False), sa.Column("completed", sa.Boolean, nullable=False),
        sa.Column("completed_at", sa.Text), sa.Column("version", sa.Integer, nullable=False),
        sa.UniqueConstraint("owner", "id", name="uq_tasks_owner_id"), schema=schema,
    )
    op.create_index("ix_tasks_owner_seq", "tasks", ["owner", "seq"], schema=schema)
    if old:
        for record in conn.exec_driver_sql("SELECT * FROM tasks_legacy ORDER BY rowid").mappings():
            task = json.loads(record["payload"])
            conn.execute(table.insert().values(
                owner=record["owner"], id=record["id"], version=record["version"],
                completed_at=record["completed_at"], text=task["text"], completed=task.get("completed", False),
                **{f: task.get(f, "") for f in ("description", "project", "date", "time", "timeEnd", "homeBlock")}
            ))
        op.drop_table("tasks_legacy")


def downgrade():
    raise RuntimeError("Restore a pre-migration backup to return to the original schema")
