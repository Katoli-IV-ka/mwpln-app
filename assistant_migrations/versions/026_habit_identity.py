"""Preserve distinct Mini App habits that happen to share a name."""

from alembic import op

revision = "026"
down_revision = "025"


def upgrade():
    op.drop_constraint("uq_habits_user_name", "habits", schema="assistant", type_="unique")


def downgrade():
    op.create_unique_constraint("uq_habits_user_name", "habits", ["user_id", "name"], schema="assistant")
