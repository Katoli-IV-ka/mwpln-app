"""Store manual task order in the daily planner."""

from alembic import op
import sqlalchemy as sa

revision = "0004_day_order"
down_revision = "0003_habits"


def upgrade():
    op.add_column("tasks", sa.Column("day_order", sa.Integer()),
                  schema="planner" if op.get_bind().dialect.name == "postgresql" else None)


def downgrade():
    op.drop_column("tasks", "day_order",
                   schema="planner" if op.get_bind().dialect.name == "postgresql" else None)
