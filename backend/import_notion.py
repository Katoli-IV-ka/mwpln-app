"""Copy one user's existing Notion connection from assistant-bot into MWPLN."""

import argparse
import json
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from app.infrastructure.crypto.token_encryption import TokenEncryption
from .database import database_url, open_engine
from .shared_planner import ensure_user, rows


def copy_connection(source, target, user, *, apply, old_encryption, new_encryption):
    """Only read the old database. Copy configuration, without creating Notion pages."""
    with source.begin() as old:
        old.exec_driver_sql("SET TRANSACTION READ ONLY, ISOLATION LEVEL REPEATABLE READ")
        token = rows(old, "SELECT encrypted_token FROM public.user_tokens WHERE user_id = :user", user=user).first()
        if not token:
            raise SystemExit("Для этого Telegram ID в старом боте нет подключения Notion.")
        config = rows(old, """
            SELECT id, database_id, sync_ready FROM public.notion_configs
            WHERE user_id = :user AND is_active ORDER BY id DESC LIMIT 1
        """, user=user).first()
        fields = []
        mappings = []
        if config:
            fields = rows(old, """
                SELECT role, field_name, field_type, extra_config FROM public.notion_field_mappings
                WHERE config_id = :id
            """, id=config.id).all()
            mappings = rows(old, """
                SELECT p.name, m.notion_project_page_id FROM public.project_notion_mappings m
                JOIN public.projects p ON p.id = m.project_id AND p.user_id = :user
                WHERE m.config_id = :id AND m.notion_project_page_id IS NOT NULL
            """, user=user, id=config.id).all()
        note = rows(old, """
            SELECT database_id, title_field, content_field FROM public.note_notion_configs
            WHERE user_id = :user AND is_active
        """, user=user).first()
    encrypted = new_encryption.encrypt(old_encryption.decrypt(bytes(token.encrypted_token)))
    with target.begin() as conn:
        existing = rows(conn, """
            SELECT 1 FROM assistant.user_tokens WHERE user_id = :user
        """, user=user).first()
        if existing:
            raise SystemExit("В новой базе уже есть подключение Notion для этого пользователя.")
        if apply:
            ensure_user(conn, user)
            rows(conn, """
                INSERT INTO assistant.user_tokens (user_id, encrypted_token)
                VALUES (:user, :encrypted) RETURNING id
            """, user=user, encrypted=encrypted)
            if config:
                destination = rows(conn, """
                    INSERT INTO assistant.notion_configs (user_id, database_id, is_active, sync_ready)
                    VALUES (:user, :database, true, :ready) RETURNING id
                """, user=user, database=config.database_id, ready=config.sync_ready).one()
                for field in fields:
                    rows(conn, """
                        INSERT INTO assistant.notion_field_mappings
                            (config_id, role, field_name, field_type, extra_config)
                        VALUES (:config, :role, :field_name, :field_type, CAST(:extra AS jsonb)) RETURNING id
                    """, config=destination.id, role=field.role, field_name=field.field_name,
                        field_type=field.field_type, extra=json.dumps(field.extra_config))
                for mapping in mappings:
                    rows(conn, """
                        INSERT INTO assistant.project_notion_mappings (project_id, config_id, notion_project_page_id)
                        SELECT id, :config, :page FROM assistant.projects
                        WHERE user_id = :user AND name = :name AND NOT is_archived
                        ON CONFLICT DO NOTHING RETURNING id
                    """, user=user, config=destination.id, page=mapping.notion_project_page_id, name=mapping.name)
                rows(conn, """
                    INSERT INTO assistant.user_features (user_id, feature, enabled)
                    VALUES (:user, 'notion', true)
                    ON CONFLICT (user_id, feature) DO UPDATE SET enabled = excluded.enabled RETURNING user_id
                """, user=user)
            if note:
                rows(conn, """
                    INSERT INTO assistant.note_notion_configs (user_id, database_id, title_field, content_field)
                    VALUES (:user, :database_id, :title_field, :content_field) RETURNING id
                """, user=user, **dict(note))
    return {"task_database": bool(config), "note_database": bool(note), "project_mappings": len(mappings)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("telegram_id", type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not 0 < args.telegram_id < 2**63:
        parser.error("Укажите Telegram ID владельца")
    source_url = make_url(os.environ["ASSISTANT_SOURCE_DATABASE_URL"])
    if source_url.get_backend_name() != "postgresql":
        parser.error("Исходная база должна быть PostgreSQL")
    source = create_engine(source_url.set(drivername="postgresql+psycopg2"), connect_args={"connect_timeout": 8})
    target = open_engine(database_url())
    try:
        report = copy_connection(
            source, target, args.telegram_id, apply=args.apply,
            old_encryption=TokenEncryption(os.environ["ASSISTANT_SOURCE_MASTER_KEY"]),
            new_encryption=TokenEncryption(os.environ["MASTER_ENCRYPTION_KEY"]),
        )
        print(json.dumps({"applied": args.apply, **report}))
    finally:
        source.dispose()
        target.dispose()


if __name__ == "__main__":
    main()
