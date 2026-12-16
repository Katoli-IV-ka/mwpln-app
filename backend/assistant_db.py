"""Migrations for the assistant tables alongside the original planner schema."""

import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from .database import ROOT, database_url


def migrate_assistant(url):
    config = Config()
    config.set_main_option("script_location", str(ROOT / "assistant_migrations"))
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(587341926)")
            conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS assistant")
            conn.exec_driver_sql("SET LOCAL search_path TO assistant, public")
            config.attributes["connection"] = conn
            command.upgrade(config, "head")
    finally:
        engine.dispose()


def main():
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    if os.getenv("PLAN_ASSISTANT_ENABLED") == "1":
        migrate_assistant(database_url(migration=True))


if __name__ == "__main__":
    main()
