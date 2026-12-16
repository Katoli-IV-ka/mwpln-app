"""Add local tasks table

Revision ID: 006
Revises: 005
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column(
            "is_completed", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column("project_name", sa.Text(), nullable=True),
        sa.Column("project_emoji", sa.String(16), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("notion_page_id", sa.String(64), nullable=True),
        sa.Column("notion_last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tasks_user_completed", "tasks", ["user_id", "is_completed"])
    op.create_index("ix_tasks_notion_page", "tasks", ["notion_page_id"])


def downgrade() -> None:
    op.drop_index("ix_tasks_notion_page", table_name="tasks")
    op.drop_index("ix_tasks_user_completed", table_name="tasks")
    op.drop_table("tasks")
