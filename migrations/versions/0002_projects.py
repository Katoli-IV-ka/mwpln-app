"""Add a versioned project catalog without changing existing tasks."""
from alembic import op
import sqlalchemy as sa

revision = "0002_projects"
down_revision = "0001_tasks"


def upgrade():
    op.create_table(
        "project_catalogs",
        sa.Column("owner", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("projects", sa.JSON, nullable=False),
        schema="planner" if op.get_bind().dialect.name == "postgresql" else None,
    )


def downgrade():
    op.drop_table("project_catalogs", schema="planner" if op.get_bind().dialect.name == "postgresql" else None)
