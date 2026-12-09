"""Database configuration shared by the API and Alembic."""
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
PG_SCHEMA = "planner"


def production():
    return bool(os.getenv("RAILWAY_ENVIRONMENT_ID")) or os.getenv("APP_ENV") == "production"


def database_url(*, migration=False):
    raw = (os.getenv("MIGRATION_DATABASE_URL") if migration else None) or os.getenv("DATABASE_URL")
    if raw:
        url = make_url(raw)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg2")
    else:
        path = Path(os.getenv("PLAN_DB", ROOT / "data" / "plan.sqlite3"))
        url = URL.create("sqlite", database=str(path))
    if production() and url.get_backend_name() != "postgresql":
        raise RuntimeError("Production requires a PostgreSQL DATABASE_URL")
    if url.get_backend_name() not in {"postgresql", "sqlite"}:
        raise ValueError("Unsupported database dialect")
    return url


def open_engine(url):
    if url.get_backend_name() == "postgresql":
        return create_engine(url, pool_pre_ping=True, pool_size=4, max_overflow=2,
                             connect_args={"connect_timeout": 8},
                             execution_options={"schema_translate_map": {None: PG_SCHEMA}})
    if url.database and url.database != ":memory:":
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, connect_args={"check_same_thread": False, "timeout": 10})


def migrate(connection):
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
