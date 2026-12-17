"""Store project visibility on the Mini App Projects screen."""

from alembic import op

revision = "031"
down_revision = "030"


def upgrade():
    op.execute("ALTER TABLE assistant.projects ADD COLUMN hidden boolean NOT NULL DEFAULT false")


def downgrade():
    op.execute("ALTER TABLE assistant.projects DROP COLUMN hidden")
