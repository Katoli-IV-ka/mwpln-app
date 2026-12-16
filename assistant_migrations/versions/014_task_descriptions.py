"""Add task descriptions.

Revision ID: 015
Revises: 013
Create Date: 2026-07-30
"""

from alembic import op

revision = "015"
down_revision = "013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The column can already exist on development databases created from the
    # current ORM before this revision was recorded. Keep the migration safe
    # to rerun from those schemas as well as from a clean Alembic history.
    op.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS description TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE tasks DROP COLUMN IF EXISTS description")
