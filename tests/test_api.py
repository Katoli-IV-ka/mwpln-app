"""Integration checks with signed launch data and a temporary SQLite database."""
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.main import create_app


def signed(user, age=0):
    fields = {"user": json.dumps({"id": user}), "auth_date": str(int(time.time()) - age)}
    key = hmac.digest(b"WebAppData", b"test-token", "sha256")
    message = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    fields["hash"] = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    return {"Authorization": "tma " + urlencode(fields)}


class TaskAPI(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.owner_id = uuid4().int % (2**60) + 1
        self.enterContext(patch.dict(os.environ, {"DATABASE_URL": os.getenv("PLAN_TEST_POSTGRES_URL", ""),
                                                  "RAILWAY_ENVIRONMENT_ID": "", "APP_ENV": "test",
                                                  "PLAN_DB": str(Path(directory) / "test.db"),
                                                  "TELEGRAM_BOT_TOKEN": "test-token"}))
        self.client = self.enterContext(TestClient(create_app()))
        self.url = "/api/tasks/" + str(uuid4())

    def save(self, payload, version, user=None):
        return self.client.put(self.url, json=payload, headers={**signed(user or self.owner_id), "X-Task-Version": str(version)})

    def test_persistence_retry_isolation_and_conflicts(self):
        task = {"text": "Подготовить макет", "project": "Дизайн", "date": "2026-12-10"}
        self.assertEqual(self.save(task, 0).json()["version"], 1)
        self.assertEqual(self.save(task, 0).json()["version"], 1)
        self.assertEqual(self.client.get("/api/tasks", headers=signed(self.owner_id + 1)).json(), [])
        self.assertEqual(self.save({"text": "Другая задача"}, 1, self.owner_id + 1).status_code, 409)
        self.assertEqual(self.save({**task, "text": "Новая версия"}, 1).json()["version"], 2)
        self.assertEqual(self.save({**task, "completed": True}, 1).status_code, 409)
        completed = self.save({**task, "completed": True}, 2).json()
        self.assertTrue(completed["completedAt"])
        with TestClient(create_app()) as reopened:
            self.assertEqual(reopened.get("/api/tasks", headers=signed(self.owner_id)).json(), [completed])
        self.assertIsNone(self.save(task, 3).json()["completedAt"])

    def test_project_lifecycle(self):
        headers = signed(self.owner_id)

        def read():
            return self.client.get("/api/projects", headers=headers).json()

        def change(method, path, version, **kwargs):
            return self.client.request(method, "/api/projects" + path,
                                       headers={**headers, "X-Project-Version": str(version)}, **kwargs)

        self.assertEqual(self.client.get("/api/projects").status_code, 401)
        self.assertEqual(read()["version"], 0)
        project = {"name": "Планы", "color": "#738fba", "excludeStats": True, "description": "На год"}
        result = change("POST", "", 0, json=project).json()
        item = result["projects"][-1]
        self.assertEqual(item, {**project, "id": item["id"], "hidden": False})
        path = "/" + item["id"]
        self.assertEqual(change("POST", "", 1, json={**project, "name": " планы "}).status_code, 409)
        self.assertEqual(change("PUT", path, 0, json=project).status_code, 409)
        self.assertEqual(change("DELETE", "/inbox", 1).status_code, 422)
        task = {"text": "Покупки", "project": "Планы", "completed": True}
        self.assertEqual(self.save(task, 0, self.owner_id + 1).status_code, 409)
        before = self.save(task, 0).json()
        self.assertEqual(change("PUT", path, 1, json={**project, "name": "Год"}).status_code, 200)
        updated, = read()["tasks"]
        self.assertEqual(updated, {**before, "project": "Год", "version": 2})
        self.assertEqual(self.save(task, 1).status_code, 409)
        self.assertEqual(change("DELETE", path, 2).status_code, 200)
        self.assertEqual(read()["tasks"], [{**before, "project": "", "version": 3}])
        self.assertNotIn("Год", [p["name"] for p in read()["projects"]])

    def test_delete_task_authorization_version_and_persistence(self):
        task = {"text": "Удалить макет", "project": "Дизайн"}
        self.save(task, 0)

        def remove(user, version):
            return self.client.delete(self.url, headers={
                **signed(user), "X-Task-Version": str(version)})

        self.assertEqual(self.client.delete(self.url, headers={"X-Task-Version": "1"}).status_code, 401)
        self.assertEqual(remove(self.owner_id + 1, 1).status_code, 409)
        self.assertEqual(remove(self.owner_id, 2).status_code, 409)
        self.assertEqual(len(self.client.get("/api/tasks", headers=signed(self.owner_id)).json()), 1)
        self.save({**task, "description": "Последняя правка"}, 1)
        self.assertEqual(remove(self.owner_id, 1).status_code, 409)
        self.assertEqual(remove(self.owner_id, 2).status_code, 204)
        self.assertEqual(self.client.get("/api/tasks", headers=signed(self.owner_id)).json(), [])
        self.assertEqual(self.client.get("/api/projects", headers=signed(self.owner_id)).json()["tasks"], [])
        with TestClient(create_app()) as reopened:
            self.assertEqual(reopened.get("/api/tasks", headers=signed(self.owner_id)).json(), [])

    def test_projects_concurrency_and_existing_tasks(self):
        headers = signed(self.owner_id)
        self.assertEqual(self.save({"text": "Задача", "project": "Дизайн"}, 0).status_code, 200)
        url = "/api/projects/design"
        project = {"name": "Работа", "color": "#738fba"}
        for values in [{"name": " "}, {"color": "red"}, {"excludeStats": "true"}]:
            response = self.client.put(url, headers={**headers, "X-Project-Version": "0"},
                                       json={**project, **values})
            self.assertEqual(response.status_code, 422)
        from concurrent.futures import ThreadPoolExecutor

        def rename(name):
            return self.client.put(url, headers={**headers, "X-Project-Version": "0"},
                                   json={**project, "name": name}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(rename, ["Работа", "Дом"])), [200, 409])
        snapshot = self.client.get("/api/projects", headers=headers).json()
        self.assertEqual(snapshot["version"], 1)
        self.assertEqual(snapshot["tasks"][0]["project"], snapshot["projects"][1]["name"])
        self.assertIn(snapshot["projects"][1]["name"], ["Работа", "Дом"])

    def test_habit_sync_and_legacy_import(self):
        headers = signed(self.owner_id)
        other = signed(self.owner_id + 1)
        endpoint = "/api/habits"
        url = endpoint + "/legacy-id"
        day = "2026-12-11"
        original = {"name": "Чтение", "weeklyCount": 5, "goal": "20", "unit": "страниц", "countSets": True}
        batch = {"day": day, "items": [{**original, "id": "legacy-id", "completed": True}]}
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        self.assertEqual(self.client.post(endpoint + "/import", headers=headers, json=batch).status_code, 200)
        row, = self.client.get(endpoint, headers=headers).json()
        self.assertEqual(row["marks"], {day: True})
        self.assertEqual(self.client.get(endpoint, headers=other).json(), [])
        self.assertEqual(self.client.put(url + "/marks/" + day, headers=other,
                                         json={"completed": False}).status_code, 404)

        version = {**headers, "X-Habit-Version": "1"}
        updated = self.client.put(url, headers=version, json={**original, "name": "Книги"}).json()
        self.assertEqual(updated["version"], 2)
        self.assertEqual(self.client.put(url, headers=version, json=original).status_code, 409)
        self.assertEqual(self.client.put(url + "/marks/2026-12-12", headers=headers,
                                         json={"completed": True}).status_code, 200)
        self.assertEqual(self.client.put(url + "/marks/" + day, headers=headers,
                                         json={"completed": False}).status_code, 200)
        self.assertEqual(self.client.post(endpoint + "/import", headers=headers, json=batch).status_code, 200)
        second_device, = self.client.get(endpoint, headers=signed(self.owner_id)).json()
        self.assertEqual(second_device["name"], "Книги")
        self.assertEqual(second_device["marks"], {"2026-12-12": True})
        self.assertEqual(self.client.delete(url, headers={**headers, "X-Habit-Version": "2"}).status_code, 200)
        self.assertEqual(self.client.post(endpoint + "/import", headers=headers, json=batch).status_code, 200)
        self.assertEqual(self.client.get(endpoint, headers=headers).json(), [])

    def test_readiness_and_entrypoints(self):
        self.assertEqual(self.client.get("/health/ready").json(), {"status": "ready"})
        for path in ["/", "/calendar.html", "/projects.html", "/habits.html", "/app.js"]:
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_concurrent_first_writes(self):
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(lambda title: self.save({"text": title}, 0).status_code, ["А", "Б"]))
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(len(self.client.get("/api/tasks", headers=signed(self.owner_id)).json()), 1)

    def test_authentication(self):
        for headers in [{}, signed(11, age=90000), {"Authorization": "tma hash=invalid"}]:
            self.assertEqual(self.client.get("/api/tasks", headers=headers).status_code, 401)

    def test_app_files_require_cache_revalidation(self):
        for path in ["/", "/projects.html", "/calendar.html", "/app.js", "/app.css", "/platform/telegram.js"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-cache, max-age=0, must-revalidate")

    def test_validation(self):
        for payload in [{"text": " "}, {"text": "А", "date": "2026-02-31"},
                        {"text": "А", "time": "11:00", "timeEnd": "10:00"}]:
            self.assertEqual(self.save(payload, 0).status_code, 422)
        self.assertEqual(self.client.get("/api/tasks", headers=signed(self.owner_id)).json(), [])


if __name__ == "__main__":
    unittest.main()
