"""Persist project emoji and local task archive state.

Revision ID: 019
Revises: 018
Create Date: 2026-08-04
"""

import sqlalchemy as sa
from alembic import op

revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("emoji", sa.String(length=64), nullable=True))
    op.add_column(
        "tasks",
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("tasks", "is_archived")
    op.drop_column("projects", "emoji")
