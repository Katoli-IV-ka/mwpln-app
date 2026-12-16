"""Persist plan drafts and number all plan items.

Revision ID: 012
Revises: 011
Create Date: 2026-07-29
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "012"
down_revision = "011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plan_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("day_label", sa.String(20), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("raw_plan", sa.Text(), nullable=True),
        sa.Column("source_message_id", sa.BigInteger(), nullable=True),
        sa.Column("preview_message_id", sa.BigInteger(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "blocks_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column("validation_error", sa.Text(), nullable=True),
        sa.UniqueConstraint("user_id", "plan_date", name="uq_plan_drafts_user_date"),
    )
    op.create_index(
        "ix_plan_drafts_source",
        "plan_drafts",
        ["user_id", "chat_id", "source_message_id"],
    )
    op.execute(
        """WITH numbered AS (
        SELECT pi.id, row_number() OVER (
            PARTITION BY pb.plan_id ORDER BY pb.position, pi.position
        ) AS n
        FROM plan_items pi JOIN plan_blocks pb ON pb.id = pi.block_id
    ) UPDATE plan_items pi SET number = numbered.n
      FROM numbered WHERE pi.id = numbered.id"""
    )
    op.alter_column("plan_items", "number", existing_type=sa.Integer(), nullable=False)


def downgrade() -> None:
    op.alter_column("plan_items", "number", existing_type=sa.Integer(), nullable=True)
    op.drop_index("ix_plan_drafts_source", table_name="plan_drafts")
    op.drop_table("plan_drafts")
