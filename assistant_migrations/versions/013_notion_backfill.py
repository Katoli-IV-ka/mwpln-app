"""Persist gated Notion task backfill batches.

Revision ID: 013
Revises: 012
Create Date: 2026-07-30
"""

import sqlalchemy as sa
from alembic import op

revision = "013"
down_revision = "012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "notion_configs",
        sa.Column(
            "sync_ready", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
    )
    op.create_table(
        "notion_import_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "config_id",
            sa.Integer(),
            sa.ForeignKey("notion_configs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(24), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )
    op.create_table(
        "notion_import_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "batch_id",
            sa.Integer(),
            sa.ForeignKey("notion_import_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("notion_page_id", sa.String(64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.UniqueConstraint("batch_id", "task_id", name="uq_notion_import_item_task"),
    )
    op.create_index(
        "ix_notion_import_batches_user_status",
        "notion_import_batches",
        ["user_id", "status"],
    )
    op.create_index(
        "ix_notion_import_items_batch_status",
        "notion_import_items",
        ["batch_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_notion_import_items_batch_status", table_name="notion_import_items")
    op.drop_index("ix_notion_import_batches_user_status", table_name="notion_import_batches")
    op.drop_table("notion_import_items")
    op.drop_table("notion_import_batches")
    op.drop_column("notion_configs", "sync_ready")
