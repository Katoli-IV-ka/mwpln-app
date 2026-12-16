"""Drop clarification_tasks table

Revision ID: 005
Revises: 004
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index(
        "ix_clarification_tasks_user_status", table_name="clarification_tasks"
    )
    op.drop_table("clarification_tasks")


def downgrade() -> None:
    op.create_table(
        "clarification_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("notion_page_id", sa.String(64), nullable=False),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("problem_description", sa.Text(), nullable=True),
        sa.Column("question", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_clarification_tasks_user_status",
        "clarification_tasks",
        ["user_id", "status"],
    )
