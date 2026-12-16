"""Add profile features and projects

Revision ID: 010
Revises: 009
Create Date: 2026-07-29
"""

import sqlalchemy as sa
from alembic import op

revision = "010"
down_revision = "009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Europe/Minsk"),
        sa.Column("language", sa.String(8), nullable=False, server_default="ru"),
    )
    op.create_table(
        "user_features",
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("feature", sa.String(32), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "projects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("user_id", "name", name="uq_projects_user_name"),
    )
    op.add_column("tasks", sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True))
    op.create_index("ix_projects_user_active", "projects", ["user_id", "is_archived"])


def downgrade() -> None:
    op.drop_index("ix_projects_user_active", table_name="projects")
    op.drop_column("tasks", "project_id")
    op.drop_table("projects")
    op.drop_table("user_features")
    op.drop_table("user_profiles")
