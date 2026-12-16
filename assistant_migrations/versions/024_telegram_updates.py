"""Deduplicate delivery retries from Telegram."""

from alembic import op

revision = "024"
down_revision = "023"


def upgrade():
    op.execute("""
    CREATE TABLE assistant.telegram_updates (
        id bigint PRIMARY KEY,
        received_at timestamptz NOT NULL DEFAULT now()
    );
    """)


def downgrade():
    op.execute("DROP TABLE assistant.telegram_updates")
