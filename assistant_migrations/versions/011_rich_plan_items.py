"""Add rich plan item metadata

Revision ID: 011
Revises: 010
Create Date: 2026-07-29
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "011"
down_revision = "010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "plan_items",
        sa.Column("kind", sa.String(16), nullable=False, server_default="main"),
    )
    op.add_column("plan_items", sa.Column("number", sa.Integer(), nullable=True))
    op.add_column(
        "plan_items",
        sa.Column(
            "sub_items",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.execute(
        """WITH numbered AS (
        SELECT pi.id, row_number() OVER (PARTITION BY pb.plan_id ORDER BY pb.position, pi.position) AS n
        FROM plan_items pi JOIN plan_blocks pb ON pb.id = pi.block_id
    ) UPDATE plan_items pi SET number = numbered.n FROM numbered WHERE pi.id = numbered.id"""
    )


def downgrade() -> None:
    op.drop_column("plan_items", "sub_items")
    op.drop_column("plan_items", "number")
    op.drop_column("plan_items", "kind")
