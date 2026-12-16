"""Keep pending Notion archives until Notion acknowledges them."""

from alembic import op

revision = "023"
down_revision = "022"


def upgrade():
    op.execute("""
    CREATE FUNCTION assistant.queue_notion_archive(owner_id bigint, notion_page text)
    RETURNS void LANGUAGE sql AS $$
        INSERT INTO assistant.notion_archives (user_id, config_id, page_id)
        SELECT user_id, id, notion_page FROM assistant.notion_configs
        WHERE user_id = owner_id AND is_active AND notion_page IS NOT NULL
        ON CONFLICT DO NOTHING
    $$;
    CREATE FUNCTION assistant.queue_deleted_task() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        PERFORM assistant.queue_notion_archive(OLD.user_id, OLD.notion_page_id);
        RETURN OLD;
    END $$;
    CREATE TRIGGER task_notion_archive BEFORE DELETE ON assistant.tasks
        FOR EACH ROW EXECUTE FUNCTION assistant.queue_deleted_task();
    """)


def downgrade():
    op.execute("""
    DROP TRIGGER task_notion_archive ON assistant.tasks;
    DROP FUNCTION assistant.queue_deleted_task();
    DROP FUNCTION assistant.queue_notion_archive(bigint, text);
    """)
