"""Add habit tracker tables

Revision ID: 004
Revises: 003
Create Date: 2026-06-09
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "habits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("emoji", sa.String(16), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("tracking_type", sa.String(20), nullable=False),
        sa.Column("tracking_mode", sa.String(20), nullable=False),
        sa.Column("primary_metric_name", sa.Text(), nullable=True),
        sa.Column("primary_unit", sa.String(32), nullable=True),
        sa.Column("secondary_metric_name", sa.Text(), nullable=True),
        sa.Column("secondary_unit", sa.String(32), nullable=True),
        sa.Column("goal_type", sa.String(20), nullable=False, server_default="optional"),
        sa.Column("goal_target", sa.Integer(), nullable=True),
        sa.Column("expected_sets", sa.Integer(), nullable=True),
        sa.Column(
            "aliases",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_habits_user_name"),
    )
    op.create_index("ix_habits_user_status", "habits", ["user_id", "status"])

    op.create_table(
        "habit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("habit_id", sa.Integer(), nullable=False),
        sa.Column("log_date", sa.Date(), nullable=False),
        sa.Column(
            "status",
            sa.String(20),
            nullable=False,
            server_default="in_progress",
        ),
        sa.Column("primary_value", sa.Integer(), nullable=True),
        sa.Column("primary_unit", sa.String(32), nullable=True),
        sa.Column("secondary_value", sa.Integer(), nullable=True),
        sa.Column("secondary_unit", sa.String(32), nullable=True),
        sa.Column("text_value", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("raw_input", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["habit_id"], ["habits.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("habit_id", "log_date", name="uq_habit_logs_habit_date"),
    )
    op.create_index("ix_habit_logs_user_date", "habit_logs", ["user_id", "log_date"])
    op.create_index("ix_habit_logs_habit_date", "habit_logs", ["habit_id", "log_date"])

    op.create_table(
        "habit_dashboards",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("dashboard_date", sa.Date(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "dashboard_date",
            name="uq_habit_dashboards_user_date",
        ),
    )


def downgrade() -> None:
    op.drop_table("habit_dashboards")
    op.drop_index("ix_habit_logs_habit_date", table_name="habit_logs")
    op.drop_index("ix_habit_logs_user_date", table_name="habit_logs")
    op.drop_table("habit_logs")
    op.drop_index("ix_habits_user_status", table_name="habits")
    op.drop_table("habits")
