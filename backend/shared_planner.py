"""The Mini App's existing API contract on the Telegram assistant database."""

import json
from datetime import date
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from .catalog import DEFAULTS
from .tasks.repository import VersionConflict


def rows(conn, sql, **params):
    return conn.execute(text(sql), params).mappings()


def ensure_user(conn, user):
    """Import the existing data once, in the same transaction as the first access."""
    conn.execute(text("INSERT INTO assistant.users (id) VALUES (:user) ON CONFLICT DO NOTHING"), {"user": user})
    imported = rows(conn, """
        INSERT INTO assistant.planner_cutover (user_id) VALUES (:user)
        ON CONFLICT DO NOTHING RETURNING user_id
    """, user=user).first()
    if imported is None:
        return
    rows(conn, """
        INSERT INTO assistant.user_profiles (user_id) VALUES (:user)
        ON CONFLICT DO NOTHING RETURNING user_id
    """, user=user)

    catalog = rows(conn, """
        SELECT projects, version FROM planner.project_catalogs WHERE owner = :user
    """, user=user).first()
    projects = catalog.projects if catalog else DEFAULTS
    for project in projects:
        if project["id"] == "inbox":
            rows(conn, """
                UPDATE assistant.planner_cutover SET inbox = CAST(:inbox AS jsonb),
                    project_version = greatest(project_version, :version)
                WHERE user_id = :user RETURNING user_id
            """, user=user, inbox=json.dumps(project), version=catalog.version if catalog else 0)
        else:
            rows(conn, """
                INSERT INTO assistant.projects (user_id, web_id, name, color, description, exclude_stats, hidden)
                VALUES (:user, :id, :name, :color, :description, :excludeStats, :hidden)
                ON CONFLICT (user_id, name) DO UPDATE
                    SET web_id = excluded.web_id, color = excluded.color,
                        description = excluded.description, exclude_stats = excluded.exclude_stats,
                        hidden = excluded.hidden
                RETURNING id
            """, user=user, **{"hidden": False, **project})
    rows(conn, """
        INSERT INTO assistant.tasks
          (user_id, web_id, version, title, description, project_id, due_date, scheduled_start,
           scheduled_end, home_block, is_completed, completed_at, notion_dirty, notion_project_dirty, day_order)
        SELECT t.owner, CAST(t.id AS uuid), t.version, t.text, t.description, p.id,
               CAST(nullif(t.date, '') AS date), t.time, t."timeEnd", t."homeBlock", t.completed,
               CAST(t.completed_at AS timestamptz), true, p.id IS NOT NULL, t.day_order
        FROM planner.tasks t LEFT JOIN assistant.projects p ON p.user_id = t.owner AND p.name = t.project
        WHERE t.owner = :user ORDER BY t.seq
        ON CONFLICT (user_id, web_id) DO NOTHING RETURNING id
    """, user=user)
    for habit in rows(conn, """
        SELECT id, version, settings, marks FROM planner.habits WHERE owner = :user
    """, user=user).all():
        if habit.settings:
            habit_id = insert_habit(conn, user, habit.id, habit.settings, habit.version)
            if habit_id:
                for day in sorted(day for day, done in habit.marks.items() if done):
                    set_mark(conn, user, habit_id, date.fromisoformat(day), True)
        else:
            # Presence of the original tombstone prevents a later client import reviving it.
            rows(conn, """
                INSERT INTO assistant.habits (user_id, web_id, version, name, status, tracking_type, tracking_mode)
                VALUES (:user, :key, :version, :name, 'archived', 'boolean', 'single_entry')
                ON CONFLICT (user_id, web_id) DO NOTHING RETURNING id
            """, user=user, key=habit.id, version=habit.version, name="Удалённая привычка " + str(uuid4()))


TASKS = """
    SELECT t.id AS internal_id, t.web_id::text AS id, t.version, t.title AS text,
           coalesce(t.description, '') AS description,
           CASE WHEN p.is_archived THEN '' ELSE coalesce(p.name, '') END AS project,
           coalesce(t.due_date::text, '') AS date, t.scheduled_start AS time,
           t.scheduled_end AS "timeEnd", t.home_block AS "homeBlock", t.is_completed AS completed,
           t.completed_at AS "completedAt", t.day_order AS "dayOrder"
    FROM assistant.tasks t LEFT JOIN assistant.projects p ON p.id = t.project_id
    WHERE t.user_id = :user AND NOT t.is_archived
"""


def present_task(row):
    task = dict(row)
    del task["internal_id"]
    if task["dayOrder"] is None:
        del task["dayOrder"]
    if task["completedAt"]:
        task["completedAt"] = task["completedAt"].isoformat()
    return task


def tasks(conn, user):
    return [present_task(row) for row in rows(conn, TASKS + " ORDER BY t.id DESC", user=user)]


def save_task(conn, user, key, version, payload):
    project = None
    if payload.project:
        project = rows(conn, """
            SELECT id FROM assistant.projects WHERE user_id = :user AND name = :name
                AND NOT is_archived FOR SHARE
        """, user=user, name=payload.project).first()
        if not project:
            raise VersionConflict

    current = rows(conn, TASKS + " AND t.web_id = CAST(:key AS uuid) FOR UPDATE OF t",
                   user=user, key=key).first()
    values = payload.model_dump()
    if current and all(current[k] == value for k, value in values.items()):
        return present_task(current)
    if (current and current.version != version) or (not current and version != 0):
        raise VersionConflict

    params = dict(values, user=user, key=key, project_id=project.id if project else None,
                  date=date.fromisoformat(payload.date) if payload.date else None)
    if not current:
        created = rows(conn, """
            INSERT INTO assistant.tasks (user_id, web_id, title, description, project_id, due_date,
                scheduled_start, scheduled_end, home_block, is_completed, notion_dirty, notion_project_dirty)
            VALUES (:user, CAST(:key AS uuid), :text, :description, :project_id, :date, :time,
                    :timeEnd, :homeBlock, :completed, true, :project_id IS NOT NULL)
            ON CONFLICT (user_id, web_id) DO NOTHING RETURNING id
        """, **params).first()
        if not created:
            raise VersionConflict
    else:
        rows(conn, """
            UPDATE assistant.tasks SET title = :text, description = :description,
                notion_project_dirty = notion_project_dirty OR project_id IS DISTINCT FROM :project_id,
                day_order = CASE WHEN due_date IS DISTINCT FROM :date
                    OR home_block IS DISTINCT FROM :homeBlock THEN NULL ELSE day_order END,
                project_id = :project_id, due_date = :date, scheduled_start = :time,
                scheduled_end = :timeEnd, home_block = :homeBlock, is_completed = :completed,
                notion_dirty = true
            WHERE user_id = :user AND web_id = CAST(:key AS uuid) RETURNING id
        """, **params)
    return present_task(rows(conn, TASKS + " AND t.web_id = CAST(:key AS uuid)", user=user, key=key).one())


def delete_task(conn, user, key, version):
    result = rows(conn, """
        UPDATE assistant.tasks SET is_archived = true, notion_dirty = false, notion_project_dirty = false
        WHERE user_id = :user AND web_id = CAST(:key AS uuid) AND version = :version
            AND NOT is_archived RETURNING id, notion_page_id
    """, user=user, key=key, version=version).first()
    if result is None:
        raise VersionConflict
    rows(conn, "SELECT assistant.queue_notion_archive(:user, :page)",
         user=user, page=result.notion_page_id)


def snapshot(conn, user):
    state = rows(conn, """
        SELECT project_version, inbox FROM assistant.planner_cutover WHERE user_id = :user
    """, user=user).one()
    projects = [state.inbox or DEFAULTS[0]]
    projects.extend(dict(project) for project in rows(conn, """
        SELECT web_id AS id, name, color, description, exclude_stats AS "excludeStats", hidden, emoji
        FROM assistant.projects WHERE user_id = :user AND NOT is_archived ORDER BY id
    """, user=user))
    return {"version": state.project_version, "projects": projects, "tasks": tasks(conn, user)}


def change_project(conn, user, version, key, project):
    rows(conn, "SELECT id FROM assistant.users WHERE id = :user FOR UPDATE", user=user)
    state = snapshot(conn, user)
    old = next((item for item in state["projects"] if item["id"] == key), None)
    if version != state["version"] or (key and not old):
        raise HTTPException(409, "Список проектов изменился. Обновите страницу.")
    if project and any(item["id"] != key and item["name"].casefold() == project.name.casefold()
                       for item in state["projects"]):
        raise HTTPException(409, "Проект с таким названием уже существует")
    if key == "inbox":
        if not project:
            raise HTTPException(422, "Входящие нельзя удалить")
        rows(conn, """
            UPDATE assistant.planner_cutover SET inbox = CAST(:inbox AS jsonb),
                project_version = project_version + 1 WHERE user_id = :user RETURNING user_id
        """, user=user, inbox=json.dumps({"id": key, **project.model_dump()}))
    elif not key:
        rows(conn, """
            INSERT INTO assistant.projects (user_id, name, color, description, exclude_stats, hidden)
            VALUES (:user, :name, :color, :description, :excludeStats, :hidden)
            ON CONFLICT (user_id, name) DO UPDATE SET is_archived = false, color = excluded.color,
                description = excluded.description, exclude_stats = excluded.exclude_stats,
                hidden = excluded.hidden RETURNING id
        """, user=user, **project.model_dump())
    elif project:
        if rows(conn, """
            SELECT id FROM assistant.projects WHERE user_id = :user AND name = :name AND web_id <> :key
        """, user=user, key=key, name=project.name).first():
            raise HTTPException(409, "Проект с таким названием уже существует")
        changed = rows(conn, """
            UPDATE assistant.projects SET name = :name, color = :color, description = :description,
                exclude_stats = :excludeStats, hidden = :hidden WHERE user_id = :user AND web_id = :key RETURNING id
        """, user=user, key=key, **project.model_dump()).one()
        if old["name"] != project.name:
            rows(conn, """
                UPDATE assistant.project_notion_mappings SET name_dirty = true
                WHERE project_id = :id RETURNING id
            """, id=changed.id)
    else:
        removed = rows(conn, """
            UPDATE assistant.projects SET is_archived = true WHERE user_id = :user AND web_id = :key
            RETURNING id
        """, user=user, key=key).one()
        rows(conn, """
            UPDATE assistant.tasks SET project_id = NULL, project_name = NULL, project_emoji = NULL,
                notion_project_dirty = true, notion_dirty = true
            WHERE user_id = :user AND project_id = :id RETURNING id
        """, user=user, id=removed.id)
    return snapshot(conn, user)


def insert_habit(conn, user, key, settings, version=1):
    # Existing Mini App goals can be free text. Retain them while importing as check-offs.
    habit = rows(conn, """
        INSERT INTO assistant.habits (user_id, web_id, version, name, tracking_type, tracking_mode,
                                      primary_unit, mini_app, goal_type, goal_target)
        VALUES (:user, :key, :version, :name, 'boolean', 'single_entry', :unit, CAST(:settings AS jsonb),
                'weekly_count', :weekly_target)
        ON CONFLICT (user_id, web_id) DO NOTHING RETURNING id
    """, user=user, key=key, version=version, name=settings["name"],
                   unit=settings["unit"][:32] or None, settings=json.dumps(settings), weekly_target=settings["weeklyCount"]).first()
    return habit.id if habit else None


def habit_rows(conn, user, key=None, *, lock=False):
    return rows(conn, """
        SELECT * FROM assistant.habits WHERE user_id = :user AND status = 'active'
    """ + (" AND web_id = :key" if key is not None else "") + " ORDER BY id"
        + (" FOR UPDATE" if lock else ""), user=user, key=key)


def present_habit(conn, user, row):
    logs = rows(conn, """
        SELECT log_date, status, primary_value, primary_unit, text_value FROM assistant.habit_logs
        WHERE user_id = :user AND habit_id = :id ORDER BY log_date
    """, user=user, id=row.id)
    records = {log.log_date.isoformat(): {k: v for k, v in log.items() if k != "log_date"} for log in logs}
    settings = row.mini_app
    return {
        "name": row.name, "description": settings.get("description", ""),
        "weeklyCount": settings.get("weeklyCount", 7),
        "goal": settings.get("goal", "") if row.tracking_type == "boolean" else str(row.goal_target or ""),
        "unit": (settings.get("unit", "") if row.tracking_type == "boolean"
                 else row.primary_unit or ""),
        "countSets": settings.get("countSets", row.tracking_mode == "daily_accumulator"),
        "id": row.web_id, "version": row.version, "trackingType": row.tracking_type,
        "trackingMode": row.tracking_mode, "goalType": row.goal_type,
        "goalTarget": row.goal_target, "records": records,
        "marks": {day: True for day, log in records.items() if log["status"] == "done"},
    }


def habit_or_404(conn, user, key):
    row = habit_rows(conn, user, key, lock=True).first()
    if not row:
        raise HTTPException(404, "Привычка удалена или недоступна")
    return row


def set_mark(conn, user, habit_id, day, completed):
    if completed:
        rows(conn, """
            INSERT INTO assistant.habit_logs (user_id, habit_id, log_date, status)
            VALUES (:user, :id, :day, 'done')
            ON CONFLICT (habit_id, log_date) DO UPDATE SET status = 'done', updated_at = now()
            RETURNING id
        """, user=user, id=habit_id, day=day)
    else:
        rows(conn, """
            DELETE FROM assistant.habit_logs WHERE user_id = :user AND habit_id = :id AND log_date = :day
                AND primary_value IS NULL AND text_value IS NULL RETURNING id
        """, user=user, id=habit_id, day=day)
        rows(conn, """
            UPDATE assistant.habit_logs SET status = 'in_progress', updated_at = now()
            WHERE user_id = :user AND habit_id = :id AND log_date = :day RETURNING id
        """, user=user, id=habit_id, day=day)
