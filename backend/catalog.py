"""Serialize project changes and task assignments for the same Telegram user."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

catalogs = sa.Table(
    "project_catalogs", sa.MetaData(),
    sa.Column("owner", sa.BigInteger, primary_key=True, autoincrement=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("projects", sa.JSON, nullable=False),
)
DEFAULTS = [
    dict(id=key, name=name, color=color, description="", excludeStats=False)
    for key, name, color in [
        ("inbox", "Входящие", "#c97052"), ("design", "Дизайн", "#b8a7ca"),
        ("development", "Разработка", "#8fb1d6"), ("brand", "Бренд", "#e9bc8e"),
        ("marketing", "Маркетинг", "#a9cdb3"),
    ]
]


def lock_catalog(conn, owner):
    query = sa.select(catalogs).where(catalogs.c.owner == owner).with_for_update()
    current = conn.execute(query).mappings().one_or_none()
    if current:
        return current
    insert = pg_insert if conn.dialect.name == "postgresql" else sqlite_insert
    conn.execute(insert(catalogs).values(owner=owner, version=0, projects=DEFAULTS)
                 .on_conflict_do_nothing(index_elements=["owner"]))
    return conn.execute(query).mappings().one()
