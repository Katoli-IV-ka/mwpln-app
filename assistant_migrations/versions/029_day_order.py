"""Store manual task order for the shared daily planner."""

from alembic import op
import sqlalchemy as sa

revision = "029"
down_revision = "028"


def upgrade():
    op.add_column("tasks", sa.Column("day_order", sa.Integer()), schema="assistant")


def downgrade():
    op.drop_column("tasks", "day_order", schema="assistant")
