"""Track explicit task project mutations for safe Notion updates.

Revision ID: 017
Revises: 016
Create Date: 2026-08-04
"""

import sqlalchemy as sa
from alembic import op

revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column(
            "notion_project_dirty",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("tasks", "notion_project_dirty")
