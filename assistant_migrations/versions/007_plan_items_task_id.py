"""Link plan items to local tasks instead of Notion pages

Revision ID: 007
Revises: 006
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Старая связь указывала на страницу Notion; локальных соответствий у неё
    # нет, поэтому колонка заменяется, а не конвертируется.
    op.drop_column("plan_items", "notion_page_id")
    op.add_column("plan_items", sa.Column("task_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_plan_items_task_id",
        "plan_items",
        "tasks",
        ["task_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Первый шаг больше не генерируется при разборе плана — он стал отдельным
    # действием у конкретной задачи в /tasks, поэтому оба поля блока не нужны.
    op.drop_column("plan_blocks", "first_step")
    op.drop_column("plan_blocks", "is_work_session")


def downgrade() -> None:
    op.add_column(
        "plan_blocks",
        sa.Column(
            "is_work_session", sa.Boolean(), nullable=True, server_default=sa.false()
        ),
    )
    op.add_column("plan_blocks", sa.Column("first_step", sa.Text(), nullable=True))

    op.drop_constraint("fk_plan_items_task_id", "plan_items", type_="foreignkey")
    op.drop_column("plan_items", "task_id")
    op.add_column(
        "plan_items", sa.Column("notion_page_id", sa.String(64), nullable=True)
    )
