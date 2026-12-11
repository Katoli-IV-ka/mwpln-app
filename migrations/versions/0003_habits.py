"""Store habits and daily marks per Telegram user."""
from alembic import op
import sqlalchemy as sa

revision = "0003_habits"
down_revision = "0002_projects"


def upgrade():
    op.create_table(
        "habits",
        sa.Column("owner", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("settings", sa.JSON(none_as_null=True)),
        sa.Column("marks", sa.JSON, nullable=False),
        schema="planner" if op.get_bind().dialect.name == "postgresql" else None,
    )


def downgrade():
    raise RuntimeError("Restore a backup to remove server-side habit storage")
