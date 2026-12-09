from alembic import context
from sqlalchemy import text

from backend.database import PG_SCHEMA, database_url, open_engine


def run(connection):
    pg = connection.dialect.name == "postgresql"
    if pg:
        # Serialize overlapping release jobs, including initial schema creation.
        connection.execute(text("SELECT pg_advisory_xact_lock(587341925)"))
        connection.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS planner")
    else:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
    context.configure(connection=connection, version_table_schema=PG_SCHEMA if pg else None)
    with context.begin_transaction():
        context.run_migrations()


existing = context.config.attributes.get("connection")
if existing is not None:
    run(existing)
else:
    engine = open_engine(database_url(migration=True))
    try:
        with engine.begin() as connection:
            run(connection)
    finally:
        engine.dispose()
