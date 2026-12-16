"""Persist the optional Notion configuration for inbox notes.

Revision ID: 021
Revises: 020
Create Date: 2026-08-04
"""

import sqlalchemy as sa
from alembic import op


revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "note_notion_configs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("database_id", sa.String(length=64), nullable=False),
        sa.Column("title_field", sa.Text(), nullable=False),
        sa.Column("content_field", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("notes", sa.Column("notion_page_id", sa.String(length=64), nullable=True))
    op.add_column(
        "notes",
        sa.Column("notion_dirty", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "notes", sa.Column("notion_last_synced_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "inbox_attachments", sa.Column("notion_block_id", sa.String(length=64), nullable=True)
    )
    op.create_index("ix_notes_dirty", "notes", ["user_id", "notion_dirty", "id"])


def downgrade() -> None:
    op.drop_index("ix_notes_dirty", table_name="notes")
    op.drop_column("inbox_attachments", "notion_block_id")
    op.drop_column("notes", "notion_last_synced_at")
    op.drop_column("notes", "notion_dirty")
    op.drop_column("notes", "notion_page_id")
    op.drop_table("note_notion_configs")
