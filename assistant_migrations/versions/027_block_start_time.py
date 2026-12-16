"""Store the optional start time of day blocks."""

from alembic import op
import sqlalchemy as sa

revision = "027"
down_revision = "026"


def upgrade():
    op.add_column("block_templates", sa.Column("start", sa.String(5), nullable=False, server_default=""),
                  schema="assistant")


def downgrade():
    op.drop_column("block_templates", "start", schema="assistant")
