"""Add sync state columns

Revision ID: 009
Revises: 008
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "009"
down_revision = "008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column(
            "notion_dirty", sa.Boolean(), nullable=False, server_default="false"
        ),
    )
    # Частичный индекс: строк с notion_dirty = true в норме единицы,
    # и подметающему запросу нужны только они.
    op.create_index(
        "ix_tasks_notion_dirty",
        "tasks",
        ["notion_dirty"],
        postgresql_where=sa.text("notion_dirty"),
    )
    op.add_column(
        "notion_configs",
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("notion_configs", "last_synced_at")
    op.drop_index("ix_tasks_notion_dirty", table_name="tasks")
    op.drop_column("tasks", "notion_dirty")
