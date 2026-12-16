"""Persist local project-to-Notion relation mappings.

Revision ID: 016
Revises: 015
Create Date: 2026-07-30
"""

import sqlalchemy as sa
from alembic import op

revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Some development databases predate the project lifecycle field while
    # already containing the `projects` table. The regular 010 migration adds
    # it on clean installs; this guard keeps the backfill below safe there too.
    op.execute(
        "ALTER TABLE projects ADD COLUMN IF NOT EXISTS is_archived BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS project_id INTEGER")
    op.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS project_name TEXT")
    op.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS project_emoji VARCHAR(16)")
    op.create_table(
        "project_notion_mappings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id",
            sa.Integer(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "config_id",
            sa.Integer(),
            sa.ForeignKey("notion_configs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("notion_project_page_id", sa.String(64), nullable=True),
        sa.Column("name_dirty", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("project_id", "config_id", name="uq_project_mapping_project_config"),
        sa.UniqueConstraint("config_id", "notion_project_page_id", name="uq_project_mapping_config_page"),
    )
    op.create_index(
        "ix_project_mapping_config_dirty",
        "project_notion_mappings",
        ["config_id", "name_dirty"],
    )
    op.execute("""
        INSERT INTO projects (user_id, name, is_archived)
        SELECT DISTINCT user_id, btrim(project_name), false
        FROM tasks
        WHERE project_id IS NULL
          AND project_name IS NOT NULL
          AND btrim(project_name) <> ''
        ON CONFLICT (user_id, name) DO NOTHING
    """)
    op.execute("""
        UPDATE tasks AS task
        SET project_id = project.id
        FROM projects AS project
        WHERE task.project_id IS NULL
          AND task.user_id = project.user_id
          AND btrim(task.project_name) = project.name
    """)


def downgrade() -> None:
    op.drop_index("ix_project_mapping_config_dirty", table_name="project_notion_mappings")
    op.drop_table("project_notion_mappings")
