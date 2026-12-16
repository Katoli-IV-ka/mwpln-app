"""Restore local project links for legacy task names.

Revision ID: 018
Revises: 017
Create Date: 2026-08-04
"""

from alembic import op

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        WITH matches AS (
            SELECT task.id AS task_id, min(project.id) AS project_id
            FROM tasks AS task
            JOIN projects AS project
              ON project.user_id = task.user_id
             AND project.is_archived = false
             AND lower(btrim(project.name)) = lower(btrim(task.project_name))
            WHERE task.project_id IS NULL
              AND task.project_name IS NOT NULL
              AND btrim(task.project_name) <> ''
            GROUP BY task.id
            HAVING count(project.id) = 1
        )
        UPDATE tasks AS task
           SET project_id = matches.project_id
          FROM matches
         WHERE task.id = matches.task_id
    """)


def downgrade() -> None:
    pass
