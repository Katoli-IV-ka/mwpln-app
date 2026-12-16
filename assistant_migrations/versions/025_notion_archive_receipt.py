"""Retain successful archive receipts so a stale Notion read cannot recreate a task."""

from alembic import op

revision = "025"
down_revision = "024"


def upgrade():
    op.execute("ALTER TABLE assistant.notion_archives ADD COLUMN archived_at timestamptz")


def downgrade():
    op.execute("ALTER TABLE assistant.notion_archives DROP COLUMN archived_at")
