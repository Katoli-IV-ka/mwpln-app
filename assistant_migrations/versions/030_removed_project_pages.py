"""Remember Notion pages explicitly removed from the local project catalog."""

from alembic import op

revision = "030"
down_revision = "029"


def upgrade():
    op.execute("""
        CREATE TABLE assistant.removed_project_pages (
            config_id integer NOT NULL REFERENCES assistant.notion_configs(id) ON DELETE CASCADE,
            page_id varchar(64) NOT NULL,
            PRIMARY KEY (config_id, page_id)
        )
    """)


def downgrade():
    op.execute("DROP TABLE assistant.removed_project_pages")
