import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.database import database_url
from backend.main import create_app
from tests.test_api import signed


class MigrationTests(unittest.TestCase):
    def test_upgrade_with_existing_task(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.sqlite3"
            conn = sqlite3.connect(path)
            with conn:
                conn.execute("CREATE TABLE tasks(owner INTEGER,id TEXT,payload TEXT,version INTEGER,"
                             "completed_at TEXT, PRIMARY KEY(owner,id))")
                conn.execute("INSERT INTO tasks VALUES(?,?,?,?,?)",
                             (11, "existing", '{"text":"Архив","completed":true}', 7, "2026-12-01T10:00:00Z"))
            conn.close()
            with patch.dict(os.environ, {"PLAN_DB": str(path), "DATABASE_URL": "", "APP_ENV": "test",
                                         "RAILWAY_ENVIRONMENT_ID": "", "TELEGRAM_BOT_TOKEN": "test-token"}):
                for _ in range(2):
                    with TestClient(create_app()) as client:
                        row, = client.get("/api/tasks", headers=signed(11)).json()
                        self.assertEqual((row["text"], row["version"], row["completedAt"]),
                                         ("Архив", 7, "2026-12-01T10:00:00Z"))

    def test_production_requires_postgres(self):
        with patch.dict(os.environ, {"APP_ENV": "production", "DATABASE_URL": ""}):
            with self.assertRaises(RuntimeError):
                database_url()
