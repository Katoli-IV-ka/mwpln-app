"""Scope day blocks to a date and preserve existing task groupings."""

from alembic import op

revision = "028"
down_revision = "027"


def upgrade():
    op.execute("""
        ALTER TABLE assistant.block_templates
          ADD COLUMN day date NOT NULL DEFAULT ((now() AT TIME ZONE 'Europe/Minsk')::date);
        ALTER TABLE assistant.block_templates DROP CONSTRAINT block_templates_pkey;
        ALTER TABLE assistant.block_templates ADD PRIMARY KEY (user_id, day, name);
        INSERT INTO assistant.block_templates (user_id, day, name, start)
        SELECT DISTINCT t.user_id, t.due_date, b.name, b.start
        FROM assistant.block_templates b
        JOIN assistant.tasks t ON t.user_id = b.user_id AND t.home_block = b.name
        WHERE t.due_date IS NOT NULL AND NOT t.is_archived
        ON CONFLICT DO NOTHING;
        ALTER TABLE assistant.block_templates ALTER COLUMN day DROP DEFAULT;
    """)


def downgrade():
    raise RuntimeError("Restore a backup to revert dated day blocks")
