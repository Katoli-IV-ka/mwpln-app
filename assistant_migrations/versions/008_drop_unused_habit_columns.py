"""Drop unused habit columns and retire the compound tracking type

Revision ID: 008
Revises: 007
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "008"
down_revision = "007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Тип «Несколько» больше не предлагается визардом; существующие привычки
    # ведут себя как числовые, поэтому конвертируем их явно.
    op.execute(
        "UPDATE habits SET tracking_type = 'number' WHERE tracking_type = 'compound'"
    )

    op.drop_column("habits", "secondary_metric_name")
    op.drop_column("habits", "secondary_unit")
    op.drop_column("habits", "expected_sets")
    op.drop_column("habits", "aliases")

    op.drop_column("habit_logs", "secondary_value")
    op.drop_column("habit_logs", "secondary_unit")
    op.drop_column("habit_logs", "notes")
    op.drop_column("habit_logs", "raw_input")


def downgrade() -> None:
    op.add_column("habit_logs", sa.Column("raw_input", sa.Text(), nullable=True))
    op.add_column("habit_logs", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column(
        "habit_logs", sa.Column("secondary_unit", sa.String(32), nullable=True)
    )
    op.add_column(
        "habit_logs", sa.Column("secondary_value", sa.Integer(), nullable=True)
    )

    op.add_column(
        "habits",
        sa.Column(
            "aliases",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )
    op.add_column("habits", sa.Column("expected_sets", sa.Integer(), nullable=True))
    op.add_column("habits", sa.Column("secondary_unit", sa.String(32), nullable=True))
    op.add_column(
        "habits", sa.Column("secondary_metric_name", sa.Text(), nullable=True)
    )
