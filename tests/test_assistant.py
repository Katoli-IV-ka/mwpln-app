"""Exercise cutover, Telegram identity and shared data against PostgreSQL."""

from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode
from uuid import uuid4

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.assistant_db import migrate_assistant
from backend.database import database_url
from backend.main import create_app

TOKEN = "12345:integration-test"


def auth(user):
    fields = {"auth_date": str(int(datetime.now(timezone.utc).timestamp())),
              "user": json.dumps({"id": user})}
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.new(key, "\n".join(f"{k}={v}" for k, v in sorted(fields.items())).encode(),
                              hashlib.sha256).hexdigest()
    return {"Authorization": "tma " + urlencode(fields)}


@unittest.skipUnless(os.getenv("PLAN_TEST_ASSISTANT_URL"), "requires a disposable PostgreSQL database")
class AssistantIntegration(unittest.TestCase):
    def setUp(self):
        self.user = uuid4().int % (2**59) + 1
        self.headers = auth(self.user)
        self.enterContext(patch.dict(os.environ, {
            "DATABASE_URL": os.environ["PLAN_TEST_ASSISTANT_URL"], "MIGRATION_DATABASE_URL": "",
            "APP_ENV": "test", "PLAN_ASSISTANT_ENABLED": "0", "PUBLIC_URL": "",
            "TELEGRAM_WEBHOOK_SECRET": "webhook-test", "SYNC_ENABLED": "false",
            "TELEGRAM_BOT_TOKEN": TOKEN, "MASTER_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        }))
        command.upgrade(Config("alembic.ini"), "head")
        migrate_assistant(database_url())

    def client(self):
        return TestClient(create_app(), headers=self.headers)

    def test_existing_records_and_bot_writes_use_same_database(self):
        task_id = str(uuid4())
        task = {"text": "Существующая задача", "project": "Дизайн", "date": "2026-12-16",
                "time": "09:00", "timeEnd": "10:00", "homeBlock": "Утро", "completed": True}
        with self.client() as old:
            saved = old.put("/api/tasks/" + task_id, json=task, headers={"X-Task-Version": "0"})
            self.assertEqual(saved.status_code, 200, saved.text)
            stamp = saved.json()["completedAt"]
            habit = old.put("/api/habits/legacy", json={"name": "Чтение", "weeklyCount": 3, "goal": "Двадцать страниц"},
                            headers={"X-Habit-Version": "0"})
            self.assertEqual(habit.status_code, 200, habit.text)
            self.assertEqual(old.put("/api/habits/legacy/marks/2026-12-16", json={"completed": True}).status_code, 200)
            self.assertEqual(old.put("/api/habits/second", json={"name": "Чтение", "weeklyCount": 7},
                                     headers={"X-Habit-Version": "0"}).status_code, 200)
        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            response = app.get("/api/projects")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["tasks"], [{**task, "description": "", "id": task_id,
                                                         "version": 1, "completedAt": stamp}])
            habits = {item["id"]: item for item in app.get("/api/habits").json()}
            self.assertEqual(set(habits), {"legacy", "second"})
            habit = habits["legacy"]
            self.assertEqual((habit["id"], habit["goal"], habit["marks"]),
                             ("legacy", "Двадцать страниц", {"2026-12-16": True}))
            # Exercise the repository called by Telegram, using the running bot's session factory.
            async def rename_through_bot():
                from app.infrastructure.database.repositories.task_repo import TaskRepo
                async with app.app.state.assistant.sessions.begin() as db:
                    repo = TaskRepo(db)
                    existing = (await repo.list_all(self.user))[0]
                    await repo.update_title(self.user, existing.id, "Правка в Telegram")

            app.portal.call(rename_through_bot)
            current = app.get("/api/tasks").json()[0]
            self.assertEqual((current["text"], current["version"]), ("Правка в Telegram", 2))
            self.assertEqual(app.put("/api/tasks/" + task_id, json=task,
                                     headers={"X-Task-Version": "1"}).status_code, 409)
            self.assertEqual(app.delete("/api/tasks/" + task_id, headers={"X-Task-Version": "2"}).status_code, 204)
            self.assertEqual(app.get("/api/tasks").json(), [])

    def test_settings_connect_notion_and_share_profile_with_telegram(self):
        from app.infrastructure.database.repositories.config_repo import ConfigRepo
        from app.infrastructure.database.repositories.profile_repo import ProfileRepo
        from app.infrastructure.database.repositories.token_repo import TokenRepo

        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            api = "/api/assistant/settings"
            runtime = app.app.state.assistant
            database = str(uuid4())
            projects = str(uuid4())
            data_source = str(uuid4())
            secret = "example-integration-token"
            payload = {"database": f"https://www.notion.so/{database}", "token": secret,
                       "title": "Задача", "status": "Статус", "done_values": ["Готово"], "date": "Дата",
                       "project": "Проекты", "description": "Описание"}
            client = AsyncMock()
            client.__aenter__.return_value = client
            client.data_sources.retrieve.return_value = {"properties": {"Проект": {"type": "title"}}}
            client.databases.retrieve.side_effect = lambda **kwargs: {
                "properties": {
                    "Задача": {"type": "title"}, "Статус": {"type": "status", "status": {
                        "options": [{"name": "В работе"}, {"name": "Готово"}]}},
                    "Дата": {"type": "date"}, "Описание": {"type": "rich_text"},
                    "Проекты": {"type": "relation", "relation": {
                        "database_id": projects, "data_source_id": data_source}},
                }
            }
            with patch.object(runtime.notion_factory, "create", return_value=client) as factory:
                schema = app.post(api + "/notion/schema", json={"database": payload["database"], "token": secret})
                self.assertEqual(schema.status_code, 200, schema.text)
                self.assertNotIn(secret, schema.text)
                invalid = app.put(api + "/notion", json={**payload, "done_values": ["Несуществующий"]})
                self.assertEqual(invalid.status_code, 422, invalid.text)
                self.assertFalse(app.get(api).json()["notion"]["connected"])
                result = app.put(api + "/notion", json=payload)
                self.assertEqual(result.status_code, 200, result.text)
                factory.assert_called_with(secret)
                self.assertEqual(app.put(api + "/timezone", json={"timezone": "Europe/Minsk"}).status_code, 200)
                self.assertEqual(app.put(api + "/timezone", json={"timezone": "Invalid/Zone"}).status_code, 422)
                settings = app.get(api)
                self.assertNotIn(secret, settings.text)
                notion = settings.json()["notion"]
                self.assertTrue(notion["connected"])
                self.assertEqual(notion["database"], database)
                project_field = next(field for field in notion["mappings"] if field["role"] == "project")
                self.assertEqual(project_field["extra_config"]["relation_data_source_id"], data_source)
                other = app.get(api, headers=auth(self.user + 1)).json()
                self.assertFalse(other["notion"]["connected"])
                self.assertEqual(app.put(api + "/notion", json={**payload, "token": None}).status_code, 200)

                async def check_shared_settings():
                    async with runtime.sessions() as db:
                        self.assertTrue(await ProfileRepo(db).is_enabled(self.user, "notion"))
                        self.assertEqual((await ConfigRepo(db).get_active_config(self.user)).database_id, database)
                        token = await TokenRepo(db).get_token(self.user)
                        self.assertNotEqual(token, secret.encode())
                        self.assertEqual(runtime.encryption.decrypt(token), secret)

                app.portal.call(check_shared_settings)
                self.assertEqual(app.delete(api + "/notion").status_code, 200)
                notion = app.get(api).json()["notion"]
                self.assertFalse(notion["connected"])
                self.assertFalse(notion["token_saved"])
                self.assertEqual(notion["database"], database)

    def test_project_visibility_keeps_tasks_and_can_be_restored(self):
        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            task = app.put("/api/tasks/" + str(uuid4()), json={"text": "Макет", "project": "Дизайн"},
                           headers={"X-Task-Version": "0"})
            self.assertEqual(task.status_code, 200, task.text)
            state = app.get("/api/projects").json()
            for key in ("design", "inbox"):
                project = next(item for item in state["projects"] if item["id"] == key)
                fields = {field: project[field] for field in ("name", "color", "description", "excludeStats")}
                for hidden in (True, False):
                    result = app.put("/api/projects/" + key, json={**fields, "hidden": hidden},
                                     headers={"X-Project-Version": str(state["version"])})
                    self.assertEqual(result.status_code, 200, result.text)
                    state = app.get("/api/projects").json()
                    saved = next(item for item in state["projects"] if item["id"] == key)
                    self.assertEqual(saved["hidden"], hidden)
                    self.assertEqual(state["tasks"], [task.json()])

    def test_removed_triage_keeps_task_inbox_and_description(self):
        from aiogram.types import Message
        from sqlalchemy import text

        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            self.assertNotIn('class="assistant-link"', app.get("/").text)
            page = app.get("/assistant.html").text
            self.assertNotIn('data-view="inbox"', page)
            self.assertNotIn('data-view="notes"', page)
            projects = app.get("/api/projects").json()
            self.assertIn("inbox", {item["id"] for item in projects["projects"]})
            with app.app.state.engine.begin() as conn:
                conn.execute(text("""
                    INSERT INTO assistant.user_features (user_id, feature, enabled)
                    VALUES (:user, 'inbox', true)
                """), {"user": self.user})
            saved = app.put("/api/tasks/" + str(uuid4()), headers={"X-Task-Version": "0"},
                            json={"text": "Входящая задача", "description": "Описание задачи"})
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["project"], "")
            self.assertEqual(app.get("/api/tasks").json()[0]["description"], "Описание задачи")
            workspace = app.get("/api/assistant/workspace").json()
            self.assertTrue({"inbox", "notes", "attachments"}.isdisjoint(workspace))
            self.assertNotIn("inbox", workspace["features"])
            self.assertEqual(app.put("/api/assistant/features/inbox", json={"enabled": True}).status_code, 422)
            api_paths = {route.path for route in app.app.routes}
            self.assertFalse(any(path.startswith(("/api/assistant/inbox", "/api/assistant/attachments"))
                                 for path in api_paths))

            sent = Message.model_validate({
                "message_id": 2, "date": int(datetime.now(timezone.utc).timestamp()),
                "chat": {"id": self.user, "type": "private"},
            })
            message = {"message_id": 1, "date": int(datetime.now(timezone.utc).timestamp()),
                       "chat": {"id": self.user, "type": "private"},
                       "from": {"id": self.user, "is_bot": False, "first_name": "Tester"}}
            headers = {"X-Telegram-Bot-Api-Secret-Token": "webhook-test"}
            with patch.object(app.app.state.assistant.bot.session, "make_request",
                              new_callable=AsyncMock, return_value=sent) as send:
                result = app.post("/telegram/webhook", headers=headers, json={
                    "update_id": self.user,
                    "message": {**message, "text": "/settings",
                                "entities": [{"type": "bot_command", "offset": 0, "length": 9}]},
                })
                self.assertEqual(result.status_code, 204)
                settings = send.await_args.args[1]
                self.assertNotIn("inbox", str(settings.reply_markup))
                result = app.post("/telegram/webhook", headers=headers, json={
                    "update_id": self.user + 1, "message": {**message, "text": "Обычная задача"},
                })
                self.assertEqual(result.status_code, 204)
                preview = send.await_args.args[1]
                self.assertIn("cap_add", str(preview.reply_markup))
                send.reset_mock()
                result = app.post("/telegram/webhook", headers=headers, json={
                    "update_id": self.user + 2, "message": {**message, "photo": [
                        {"file_id": "photo", "file_unique_id": "photo-unique", "width": 1, "height": 1}
                    ]},
                })
                self.assertEqual(result.status_code, 204)
                send.assert_not_awaited()

    def test_plan_and_user_isolation(self):
        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            result = app.post("/api/assistant/plan/draft", json={"date": "2026-12-16", "text": "Утро\n- Сделать задачу"})
            self.assertEqual(result.status_code, 200, result.text)
            draft = result.json()
            self.assertIsNone(app.get("/api/assistant/plan/2026-12-16",
                                      headers=auth(self.user + 1)).json()["draft"])
            result = app.post(f"/api/assistant/plan/draft/{draft['id']}/confirm", json={"revision": draft["revision"]})
            self.assertEqual(result.status_code, 200, result.text)
            item = result.json()["blocks"][0]["items"][0]
            self.assertEqual(app.put(f"/api/assistant/plan/items/{item['id']}", json={"completed": True}).status_code, 200)
            self.assertTrue(app.get("/api/assistant/plan/2026-12-16").json()["plan"]["blocks"][0]["items"][0]["is_completed"])
            self.assertEqual(app.post("/telegram/webhook", json={"update_id": 1}).status_code, 401)
            self.assertEqual(app.post("/telegram/webhook", json={"update_id": 1},
                                      headers={"X-Telegram-Bot-Api-Secret-Token": "webhook-test"}).status_code, 204)

    def test_telegram_update_delivered_once_and_week_goal_shared(self):
        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            event = {
                "update_id": self.user,
                "message": {"message_id": 1, "date": int(datetime.now(timezone.utc).timestamp()),
                            "chat": {"id": self.user, "type": "private"},
                            "from": {"id": self.user, "is_bot": False, "first_name": "Tester"},
                            "text": "/week Общая цель",
                            "entities": [{"type": "bot_command", "offset": 0, "length": 5}]},
            }
            header = {"X-Telegram-Bot-Api-Secret-Token": "webhook-test"}
            with patch.object(app.app.state.assistant.bot.session, "make_request", new_callable=AsyncMock) as send:
                for _ in range(2):
                    result = app.post("/telegram/webhook", json=event, headers=header)
                    self.assertEqual(result.status_code, 204, result.text)
                send.assert_awaited_once()
            from zoneinfo import ZoneInfo
            today = datetime.now(ZoneInfo("Europe/Minsk")).date()
            self.assertEqual(app.get(f"/api/assistant/local/{today}").json()["goal"], "Общая цель")

    def test_notion_archive_survives_failed_delivery(self):
        from sqlalchemy import text
        from app.domain.entities.notion_config import NotionConfig

        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            task_id = str(uuid4())
            response = app.put("/api/tasks/" + task_id, json={"text": "Синхронизировать"},
                               headers={"X-Task-Version": "0"})
            self.assertEqual(response.status_code, 200, response.text)
            engine = app.app.state.engine
            with engine.begin() as conn:
                config_id = conn.execute(text("""
                    INSERT INTO assistant.notion_configs (user_id, database_id, is_active)
                    VALUES (:user, :db, true) RETURNING id
                """), {"user": self.user, "db": str(uuid4())}).scalar_one()
                conn.execute(text("UPDATE assistant.tasks SET notion_page_id = 'fake-page' WHERE user_id = :user"),
                             {"user": self.user})
            self.assertEqual(app.delete("/api/tasks/" + task_id, headers={"X-Task-Version": "1"}).status_code, 204)
            sync = app.app.state.assistant.sync
            config = NotionConfig(config_id, self.user, "fake-db")
            with patch.object(sync._task_updater, "archive", side_effect=[RuntimeError("offline"), None]) as archive:
                with self.assertLogs("app.infrastructure.sync.notion_sync", level="ERROR"):
                    app.portal.call(sync._archive_pending, None, config, self.user)
                with engine.connect() as conn:
                    self.assertEqual(conn.execute(text("""
                        SELECT count(*) FROM assistant.notion_archives WHERE user_id = :user AND archived_at IS NULL
                    """), {"user": self.user}).scalar_one(), 1)
                app.portal.call(sync._archive_pending, None, config, self.user)
                self.assertEqual(archive.await_count, 2)
            with engine.connect() as conn:
                self.assertEqual(conn.execute(text("""
                    SELECT count(*) FROM assistant.notion_archives WHERE user_id = :user AND archived_at IS NULL
                """), {"user": self.user}).scalar_one(), 0)

    def test_notion_pull_preserves_unmapped_project_and_pushes_web_edit(self):
        from types import SimpleNamespace
        from sqlalchemy import text
        from app.domain.entities.notion_config import NotionConfig

        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            task_id = str(uuid4())
            path = "/api/tasks/" + task_id
            new_task = {"text": "Локальная задача", "project": "Дизайн", "time": "10:00"}
            response = app.put(path, json=new_task, headers={"X-Task-Version": "0"})
            self.assertEqual(response.status_code, 200, response.text)
            with app.app.state.engine.begin() as conn:
                config_id = conn.execute(text("""
                    INSERT INTO assistant.notion_configs (user_id, database_id, is_active)
                    VALUES (:user, :db, true) RETURNING id
                """), {"user": self.user, "db": str(uuid4())}).scalar_one()
                conn.execute(text("""
                    UPDATE assistant.tasks SET notion_page_id = 'fake-page', notion_dirty = false,
                        notion_project_dirty = false WHERE user_id = :user
                """), {"user": self.user})
            config = NotionConfig(config_id, self.user, "fake-db")
            remote = SimpleNamespace(id="fake-page", title="Правка из Notion", is_completed=False,
                                     date=None, description=None, project_page_ids=[])
            sync = app.app.state.assistant.sync
            with patch.object(sync._task_fetcher, "fetch_tasks", new_callable=AsyncMock, return_value=[remote]):
                app.portal.call(sync._pull, None, config, self.user)
            task = app.get("/api/tasks").json()[0]
            self.assertEqual((task["text"], task["project"], task["time"]),
                             ("Правка из Notion", "Дизайн", "10:00"))
            changed = app.put(path, json={**new_task, "text": "Правка из Mini App"},
                              headers={"X-Task-Version": str(task["version"])})
            self.assertEqual(changed.status_code, 200, changed.text)
            with patch.object(sync._task_updater, "update_title", new_callable=AsyncMock) as update_title, \
                    patch.object(sync._task_updater, "update_due_date", new_callable=AsyncMock), \
                    patch.object(sync._task_updater, "mark_not_done", new_callable=AsyncMock):
                app.portal.call(sync._push_pending, None, config, self.user)
                update_title.assert_awaited_once_with(None, "fake-page", "Правка из Mini App", config)
            with app.app.state.engine.connect() as conn:
                self.assertFalse(conn.execute(text("""
                    SELECT notion_dirty FROM assistant.tasks WHERE user_id = :user
                """), {"user": self.user}).scalar_one())

    def test_notion_projects_sync_before_tasks_and_recover_after_a_lost_response(self):
        from types import SimpleNamespace

        from app.domain.entities.field_mapping import FieldMapping
        from app.domain.value_objects.field_role import FieldRole
        from app.domain.value_objects.notion_field_type import NotionFieldType
        from app.infrastructure.database.repositories.config_repo import ConfigRepo
        from app.infrastructure.database.repositories.project_repo import ProjectRepo

        def notion_project(page_id, title):
            return {"id": page_id, "properties": {
                "Название": {"type": "title", "title": [{"plain_text": title}]}
            }}

        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            current = app.get("/api/projects").json()
            web_project = app.post("/api/projects", json={"name": "Новый веб-проект", "color": "#aabbcc"},
                                   headers={"X-Project-Version": str(current["version"])})
            self.assertEqual(web_project.status_code, 200, web_project.text)
            task = app.put("/api/tasks/" + str(uuid4()), json={"text": "Локальная задача", "project": "Новый веб-проект"},
                           headers={"X-Task-Version": "0"})
            self.assertEqual(task.status_code, 200, task.text)
            sync = app.app.state.assistant.sync

            async def prepare():
                async with app.app.state.assistant.sessions.begin() as db:
                    bot_project = await ProjectRepo(db).create(self.user, "Проект из Telegram")
                    config = await ConfigRepo(db).save_config(self.user, "task-db", [
                        FieldMapping(FieldRole.TITLE, "Название", NotionFieldType.TITLE),
                        FieldMapping(FieldRole.STATUS, "Готово", NotionFieldType.CHECKBOX),
                        FieldMapping(FieldRole.PROJECT, "Проекты", NotionFieldType.RELATION, {
                            "relation_database_id": "project-db",
                            "relation_data_source_id": "project-source",
                        }),
                    ])
                    return config, bot_project.id

            config, bot_project_id = app.portal.call(prepare)
            default_projects = {item["name"] for item in current["projects"] if item["id"] != "inbox"}
            pages = [notion_project("known-" + name, name) for name in default_projects]
            pages.append(notion_project("remote-project", "Проект из Notion"))
            source = AsyncMock()
            source.retrieve.return_value = {"properties": {"Название": {"type": "title"}}}
            source.query.side_effect = lambda **kwargs: {"results": list(pages)}
            client = SimpleNamespace(data_sources=source, databases=AsyncMock(), pages=AsyncMock(),
                                     aclose=AsyncMock())
            client.databases.retrieve.return_value = {"properties": {"Название": {"type": "title"}}}

            async def create_page(*, parent, properties):
                if parent.get("data_source_id") == "project-source":
                    title = properties["Название"]["title"][0]["text"]["content"]
                    page = notion_project(str(uuid4()), title)
                    pages.append(page)
                    if title == "Новый веб-проект":
                        raise RuntimeError("Connection lost after the page was created")
                    return page
                return {"id": "pushed-task"}

            client.pages.create.side_effect = create_page
            remote = SimpleNamespace(id="remote-task", title="Задача из Notion", is_completed=False,
                                     date=None, description=None, project_page_ids=["remote-project"], updated_time=None)
            with patch.object(sync, "_load_context", new_callable=AsyncMock, return_value=(config, "fake")), \
                    patch.object(sync._notion_factory, "create", return_value=client), \
                    patch.object(sync._task_fetcher, "fetch_tasks", new_callable=AsyncMock,
                                 return_value=[remote]):
                with self.assertLogs(level="ERROR"):
                    app.portal.call(sync._sync_user, self.user)
                self.assertFalse(any(call.kwargs["parent"] == {"database_id": "task-db"}
                                     for call in client.pages.create.await_args_list))

                app.portal.call(sync._sync_user, self.user)
                task_create = client.pages.create.await_args_list[-1].kwargs
                web_page_id = next(page["id"] for page in pages if
                                   page["properties"]["Название"]["title"][0]["plain_text"] == "Новый веб-проект")
                self.assertEqual(task_create["parent"], {"database_id": "task-db"})
                self.assertEqual(task_create["properties"]["Проекты"], {"relation": [{"id": web_page_id}]})
                tasks = {item["text"]: item for item in app.get("/api/tasks").json()}
                self.assertEqual(tasks["Задача из Notion"]["project"], "Проект из Notion")

                remote_task = tasks["Задача из Notion"]
                moved = app.put("/api/tasks/" + remote_task["id"],
                                json={"text": remote_task["text"], "project": "Проект из Telegram"},
                                headers={"X-Task-Version": str(remote_task["version"])})
                self.assertEqual(moved.status_code, 200, moved.text)
                app.portal.call(sync._sync_user, self.user)
                bot_page_id = next(page["id"] for page in pages if
                                   page["properties"]["Название"]["title"][0]["plain_text"] == "Проект из Telegram")
                client.pages.update.assert_any_await(
                    page_id="remote-task", properties={"Проекты": {"relation": [{"id": bot_page_id}]}}
                )

                async def check_bot_catalog_and_delete():
                    async with app.app.state.assistant.sessions.begin() as db:
                        repo = ProjectRepo(db)
                        self.assertIn("Проект из Notion", [item.name for item in await repo.list_active(self.user)])
                        await repo.delete_with_tasks(self.user, bot_project_id)

                app.portal.call(check_bot_catalog_and_delete)
                app.portal.call(sync._sync_user, self.user)
                names = [item["name"] for item in app.get("/api/projects").json()["projects"]]
                self.assertEqual(names.count("Новый веб-проект"), 1)
                self.assertNotIn("Проект из Telegram", names)
                self.assertEqual(client.pages.create.await_count, 3)

    def test_day_block_start_and_rename_keep_tasks_attached(self):
        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        with self.client() as app:
            self.assertEqual(app.post("/api/assistant/blocks", params={"day": "2026-12-16"},
                                      json={"name": "Утро", "start": "09:30"}).status_code, 200)
            task = app.put("/api/tasks/" + str(uuid4()),
                           json={"text": "План", "homeBlock": "Утро", "date": "2026-12-16"},
                           headers={"X-Task-Version": "0"})
            self.assertEqual(task.status_code, 200)
            self.assertEqual(app.post("/api/assistant/blocks", params={"day": "2026-12-17"},
                                      json={"name": "Утро", "start": "10:30"}).status_code, 200)
            changed = app.put("/api/assistant/blocks", params={"name": "Утро", "day": "2026-12-16"},
                              json={"name": "День", "start": "12:00"})
            self.assertEqual(changed.status_code, 200, changed.text)
            snapshot = app.get("/api/assistant/local/2026-12-16").json()
            self.assertEqual(snapshot["blocks"], [{"name": "День", "start": "12:00"}])
            self.assertEqual(app.get("/api/tasks").json()[0]["homeBlock"], "День")
            other_day = app.get("/api/assistant/local/2026-12-17").json()
            self.assertEqual(other_day["blocks"], [{"name": "Утро", "start": "10:30"}])


    def test_drag_reorders_and_moves_tasks_in_same_day(self):
        os.environ["PLAN_ASSISTANT_ENABLED"] = "1"
        day = "2026-12-16"
        with self.client() as app:
            self.assertEqual(app.post("/api/assistant/blocks", params={"day": day},
                                      json={"name": "Утро"}).status_code, 200)
            first, second = str(uuid4()), str(uuid4())
            for task, title in ((first, "Первая"), (second, "Вторая")):
                saved = app.put("/api/tasks/" + task, json={"date": day, "text": title},
                                headers={"X-Task-Version": "0"})
                self.assertEqual(saved.status_code, 200, saved.text)
            for excluded_date in ("", "2026-12-17"):
                excluded = str(uuid4())
                stored = app.put("/api/tasks/" + excluded, json={"date": excluded_date, "text": "Другая задача"},
                                 headers={"X-Task-Version": "0"})
                self.assertEqual(stored.status_code, 200, stored.text)
                move = {"day": day, "task_id": excluded, "version": 1, "block": "", "before": second}
                self.assertEqual(app.post("/api/tasks/day-order", json=move).status_code, 409)
                move.update(task_id=first, before=excluded)
                self.assertEqual(app.post("/api/tasks/day-order", json=move).status_code, 409)
            payload = {"day": day, "task_id": first, "version": 1, "block": "", "before": second}
            reordered = app.post("/api/tasks/day-order", json=payload)
            self.assertEqual(reordered.status_code, 200, reordered.text)
            self.assertEqual([(task["id"], task["dayOrder"]) for task in reordered.json()],
                             [(first, 0), (second, 1)])
            self.assertEqual(app.post("/api/tasks/day-order", json=payload).status_code, 409)
            moved = app.post("/api/tasks/day-order", json={"day": day, "task_id": first,
                                                         "version": 2, "block": "Утро"})
            self.assertEqual(moved.status_code, 200, moved.text)
            task = next(task for task in app.get("/api/tasks").json() if task["id"] == first)
            self.assertEqual((task["homeBlock"], task["dayOrder"], task["date"], task["text"]),
                             ("Утро", 0, day, "Первая"))
