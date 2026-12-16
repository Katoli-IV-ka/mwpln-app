"""Shared plan, inbox and settings operations for the Mini App."""

from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import text

from app.application.use_cases.inbox_triage import InboxTriageUseCase
from app.application.use_cases.plan_draft import PlanDraftUseCase
from app.application.use_cases.prepare_plan import PreparePlanUseCase
from app.domain.entities.inbox import InboxKind
from app.domain.entities.profile import Feature
from app.infrastructure.database.repositories.day_plan_repo import DayPlanRepo
from app.infrastructure.database.repositories.inbox_repo import InboxRepo
from app.infrastructure.database.repositories.note_notion_config_repo import NoteNotionConfigRepo
from app.infrastructure.database.repositories.note_repo import NoteRepo
from app.infrastructure.database.repositories.plan_draft_repo import PlanDraftRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.reminder_repo import ReminderRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo

from bot_runtime import BotRuntime

from .auth import owner
from .shared_planner import ensure_user, rows

router = APIRouter(prefix="/api/assistant")
Owner = Annotated[int, Depends(owner)]
Name = Annotated[str, Field(min_length=1, max_length=60)]


def active(request: Request, user: Owner) -> BotRuntime:
    runtime = request.app.state.assistant
    if runtime is None:
        raise HTTPException(404)
    with request.app.state.engine.begin() as conn:
        ensure_user(conn, user)
    return runtime


Runtime = Annotated[BotRuntime, Depends(active)]


class Payload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Block(Payload):
    name: Name
    start: str = Field(default="", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$|^$")


class LocalData(Payload):
    blocks: list[Name | Block] = Field(default_factory=list, max_length=200)
    goal: str = Field(default="", max_length=1000)
    week: date


class Goal(Payload):
    goal: str = Field(max_length=1000)


class InboxText(Payload):
    text: str = Field(min_length=1, max_length=8000)


class Triage(Payload):
    action: Literal["task", "note", "reminder", "defer", "delete", "undo"]
    title: str = Field(default="", max_length=1000)
    content: str | None = Field(default=None, max_length=8000)
    scheduled_at: AwareDatetime | None = None


class Draft(Payload):
    date: date
    text: str = Field(min_length=1, max_length=8000)


class Revision(Payload):
    revision: int = Field(ge=0)


class Completion(Payload):
    completed: bool


class FeatureSetting(Payload):
    enabled: bool


def monday(day):
    return day - timedelta(days=day.weekday())


@router.get("/local/{week}")
def local_data(request: Request, user: Owner, runtime: Runtime, week: date):
    with request.app.state.engine.connect() as conn:
        blocks = rows(conn, """
            SELECT name, start FROM assistant.block_templates WHERE user_id = :user AND day = :day ORDER BY position
        """, user=user, day=week)
        goal = rows(conn, """
            SELECT goal FROM assistant.week_goals WHERE user_id = :user AND week_start = :week
        """, user=user, week=monday(week)).first()
        return {"blocks": [dict(block) for block in blocks], "goal": goal.goal if goal else ""}


@router.post("/local/import")
def import_local(request: Request, user: Owner, runtime: Runtime, payload: LocalData):
    with request.app.state.engine.begin() as conn:
        for block in payload.blocks:
            if isinstance(block, str):
                block = Block(name=block)
            insert_block(conn, user, payload.week, block)
        if payload.goal:
            rows(conn, """
                INSERT INTO assistant.week_goals (user_id, week_start, goal) VALUES (:user, :week, :goal)
                ON CONFLICT DO NOTHING RETURNING user_id
            """, user=user, week=monday(payload.week), goal=payload.goal)
    return {"ok": True}


def insert_block(conn, user, day, block):
    rows(conn, """
        INSERT INTO assistant.block_templates (user_id, day, name, start) VALUES (:user, :day, :name, :start)
        ON CONFLICT DO NOTHING RETURNING user_id
    """, user=user, day=day, **block.model_dump())


@router.post("/blocks")
def add_block(request: Request, user: Owner, runtime: Runtime, payload: Block, day: date):
    with request.app.state.engine.begin() as conn:
        insert_block(conn, user, day, payload)
    return {"ok": True}


@router.put("/blocks")
def edit_block(request: Request, user: Owner, runtime: Runtime, name: Name, payload: Block, day: date):
    with request.app.state.engine.begin() as conn:
        if payload.name != name and rows(conn, """
            SELECT 1 FROM assistant.block_templates WHERE user_id = :user AND day = :day AND lower(name) = lower(:name)
                AND name <> :old
        """, user=user, day=day, name=payload.name, old=name).first():
            raise HTTPException(409, "Такой блок уже есть")
        edited = rows(conn, """
            UPDATE assistant.block_templates SET name = :name, start = :start
            WHERE user_id = :user AND day = :day AND name = :old RETURNING name
        """, user=user, day=day, old=name, **payload.model_dump()).first()
        if edited is None:
            raise HTTPException(404, "Блок не найден")
        if payload.name != name:
            rows(conn, """
                UPDATE assistant.tasks SET home_block = :name
                WHERE user_id = :user AND due_date = :day AND home_block = :old RETURNING id
            """, user=user, day=day, old=name, name=payload.name)
    return {"ok": True}


@router.delete("/blocks")
def remove_block(request: Request, user: Owner, runtime: Runtime, name: Name, day: date):
    with request.app.state.engine.begin() as conn:
        rows(conn, """
            DELETE FROM assistant.block_templates WHERE user_id = :user AND day = :day AND name = :name RETURNING user_id
        """, user=user, day=day, name=name)
        rows(conn, """
            UPDATE assistant.tasks SET home_block = '' WHERE user_id = :user AND due_date = :day AND home_block = :name RETURNING id
        """, user=user, day=day, name=name)
    return {"ok": True}


@router.put("/goal/{week}")
def save_goal(request: Request, user: Owner, runtime: Runtime, week: date, payload: Goal):
    with request.app.state.engine.begin() as conn:
        rows(conn, """
            INSERT INTO assistant.week_goals (user_id, week_start, goal) VALUES (:user, :week, :goal)
            ON CONFLICT (user_id, week_start) DO UPDATE SET goal = excluded.goal RETURNING user_id
        """, user=user, week=monday(week), goal=payload.goal)
    return {"ok": True}


@router.get("/workspace")
async def workspace(user: Owner, runtime: Runtime):
    async with runtime.sessions.begin() as db:
        # Bounded queries omit the image bytes. Attachments have their own owner-checked route.
        result = await db.execute(text("""
            SELECT id, kind, content, status, created_at, delete_after FROM assistant.inbox_items
            WHERE user_id = :user AND status IN ('pending', 'deferred', 'deletion_pending')
                AND (delete_after IS NULL OR delete_after > now())
            ORDER BY id DESC LIMIT 100
        """), {"user": user})
        inbox = [dict(row) for row in result.mappings()]
        result = await db.execute(text("""
            SELECT id, title, content, notion_dirty FROM assistant.notes
            WHERE user_id = :user ORDER BY id DESC LIMIT 100
        """), {"user": user})
        notes = [dict(row) for row in result.mappings()]
        result = await db.execute(text("""
            SELECT a.id, a.item_id, a.note_id FROM assistant.inbox_attachments a
            JOIN assistant.inbox_items i ON i.id = a.item_id
            WHERE i.user_id = :user AND
              (a.item_id = ANY(CAST(:items AS integer[])) OR a.note_id = ANY(CAST(:notes AS integer[])))
        """), {"user": user, "items": [item["id"] for item in inbox], "notes": [note["id"] for note in notes]})
        attachments = [dict(row) for row in result.mappings()]
        result = await db.execute(text("""
            SELECT id, content, scheduled_at, status FROM assistant.reminders
            WHERE user_id = :user ORDER BY scheduled_at DESC LIMIT 100
        """), {"user": user})
        reminders = [dict(row) for row in result.mappings()]
        profile = await ProfileRepo(db).get_or_create(user)
        result = await db.execute(text("""
            SELECT EXISTS(SELECT FROM assistant.notion_configs WHERE user_id = :user AND is_active),
                   EXISTS(SELECT FROM assistant.note_notion_configs WHERE user_id = :user AND is_active)
        """), {"user": user})
        tasks_notion, notes_notion = result.one()
    return {"inbox": inbox, "notes": notes, "attachments": attachments, "reminders": reminders,
            "features": sorted(profile.enabled_features) if profile else [],
            "timezone": profile.timezone if profile else "Europe/Minsk",
            "notion": {"tasks": tasks_notion, "notes": notes_notion},
            "bot": runtime.settings.bot_username}


@router.get("/attachments/{attachment_id}")
async def attachment(user: Owner, runtime: Runtime, attachment_id: int):
    async with runtime.sessions.begin() as db:
        result = await db.execute(text("""
            SELECT a.content_bytes, a.mime_type FROM assistant.inbox_attachments a
            JOIN assistant.inbox_items i ON i.id = a.item_id
            WHERE a.id = :id AND i.user_id = :user
        """), {"user": user, "id": attachment_id})
        image = result.first()
    if not image or image.mime_type not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
        raise HTTPException(404)
    return Response(image.content_bytes, media_type=image.mime_type, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@router.post("/inbox")
async def capture(user: Owner, runtime: Runtime, payload: InboxText):
    async with runtime.sessions.begin() as db:
        item = await InboxRepo(db).capture_text(user, payload.text, InboxKind.TEXT)
    return {"id": item.id}


@router.post("/inbox/{item_id}")
async def triage(user: Owner, runtime: Runtime, item_id: int, payload: Triage):
    async with runtime.sessions.begin() as db:
        inbox = InboxRepo(db)
        action = InboxTriageUseCase(TaskRepo(db), NoteRepo(db), ReminderRepo(db),
                                   inbox, NoteNotionConfigRepo(db))
        item = await inbox.get(user, item_id)
        if item is None:
            raise HTTPException(404)
        title = payload.title or (item.content or "Запись из входящих").splitlines()[0][:1000]
        now = datetime.now(timezone.utc)
        match payload.action:
            case "task":
                result = await action.save_as_task(user, item_id, title)
            case "note":
                result = await action.save_as_note(user, item_id, title, payload.content if payload.content is not None else item.content)
            case "reminder":
                if payload.scheduled_at is None or payload.scheduled_at <= now:
                    raise HTTPException(422, "Выберите дату и время в будущем")
                result = await action.save_as_reminder(user, item_id, payload.content or title, payload.scheduled_at)
            case "defer":
                result = await action.defer(user, item_id)
            case "delete":
                result = await action.start_delete(user, item_id, now)
            case "undo":
                result = await inbox.undo_delete(user, item_id, now)
        if result is None:
            raise HTTPException(409, "Запись уже обработана")
    if payload.action == "task":
        runtime.schedule_sync(user)
    if payload.action == "note" and result.notion_dirty:
        runtime.note_sync.schedule_sync(user)
    return {"ok": True}


@router.put("/features/{feature}")
async def feature(user: Owner, runtime: Runtime, feature: Feature, payload: FeatureSetting):
    async with runtime.sessions.begin() as db:
        await ProfileRepo(db).set_feature(user, feature, payload.enabled)
    return {"ok": True}


def planner(db, runtime):
    day_repo = DayPlanRepo(db)
    return PlanDraftUseCase(
        PlanDraftRepo(db), PreparePlanUseCase(TaskRepo(db), runtime.plan_processor, ProfileRepo(db)), day_repo
    )


@router.get("/plan/{day}")
async def day_plan(user: Owner, runtime: Runtime, day: date):
    async with runtime.sessions.begin() as db:
        plan = await DayPlanRepo(db).get_plan_for_date(user, day)
        draft = await PlanDraftRepo(db).get_active_for_date(user, day)
    return {"plan": asdict(plan) if plan else None, "draft": asdict(draft) if draft else None}


@router.post("/plan/draft")
async def prepare(user: Owner, runtime: Runtime, payload: Draft):
    async with runtime.sessions.begin() as db:
        await db.execute(text("SELECT id FROM assistant.users WHERE id = :user FOR UPDATE"), {"user": user})
        try:
            draft = await planner(db, runtime).submit(user, payload.date, user, None, payload.text)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    return asdict(draft)


@router.post("/plan/draft/{draft_id}/confirm")
async def confirm(user: Owner, runtime: Runtime, draft_id: int, payload: Revision):
    async with runtime.sessions.begin() as db:
        draft = await PlanDraftRepo(db).get_by_id(user, draft_id)
        if not draft:
            raise HTTPException(404)
        existing = await DayPlanRepo(db).get_plan_for_date(user, draft.plan_date)
        if existing:
            await DayPlanRepo(db).delete_plan(existing.id)
        result = await planner(db, runtime).confirm(user, draft_id, payload.revision)
        if result is None:
            raise HTTPException(409, "Черновик уже изменился")
    return asdict(result[1])


@router.delete("/plan/draft/{draft_id}")
async def cancel(user: Owner, runtime: Runtime, draft_id: int):
    async with runtime.sessions.begin() as db:
        await planner(db, runtime).cancel(user, draft_id)
    return {"ok": True}


@router.put("/plan/items/{item_id}")
async def complete_item(user: Owner, runtime: Runtime, item_id: int, payload: Completion):
    async with runtime.sessions.begin() as db:
        result = await db.execute(text("""
            UPDATE assistant.plan_items i SET is_completed = :completed
            FROM assistant.plan_blocks b JOIN assistant.day_plans d ON b.plan_id = d.id
            WHERE d.user_id = :user AND i.id = :id AND i.block_id = b.id RETURNING i.task_id
        """), {"user": user, "id": item_id, "completed": payload.completed})
        item = result.first()
        if item is None:
            raise HTTPException(404)
        if item.task_id:
            await TaskRepo(db).set_completed(user, item.task_id, payload.completed)
    if item.task_id:
        runtime.schedule_sync(user)
    return {"ok": True}


class HabitTracking(Payload):
    version: int = Field(ge=1)
    tracking_type: Literal["boolean", "number", "duration"]
    tracking_mode: Literal["single_entry", "daily_accumulator"]
    goal_type: Literal["optional", "daily", "weekly_count", "monthly_count"]
    goal_target: int | None = Field(default=None, ge=1, le=100000)
    primary_unit: str = Field(default="", max_length=32)


class HabitValue(Payload):
    value: int = Field(ge=1, le=100000)
    add: bool = False


async def lock_habit(db, user, key):
    result = await db.execute(text("""
        SELECT id, version FROM assistant.habits
        WHERE user_id = :user AND web_id = :key AND status = 'active' FOR UPDATE
    """), {"user": user, "key": key})
    row = result.first()
    if not row:
        raise HTTPException(404)
    return row


@router.put("/habits/{key}/tracking")
async def set_habit_tracking(user: Owner, runtime: Runtime, key: str, payload: HabitTracking):
    from app.application.use_cases.habit_settings import HabitSettingsUseCase
    from app.domain.exceptions import BotDomainError
    from app.infrastructure.database.repositories.habit_repo import HabitRepo

    async with runtime.sessions.begin() as db:
        row = await lock_habit(db, user, key)
        if payload.version != row.version:
            raise HTTPException(409, "Привычка изменилась. Обновите страницу.")
        repo = HabitRepo(db)
        habit = await repo.get_habit(user, row.id)
        try:
            await HabitSettingsUseCase(repo).update_habit(user, row.id, {
                **asdict(habit), **payload.model_dump(exclude={"version"}),
                "quick_add_values": habit.config.get("quick_add_values"),
            })
        except BotDomainError as error:
            raise HTTPException(422, str(error)) from None
    return {"ok": True}


@router.put("/habits/{key}/values/{day}")
async def put_habit_value(user: Owner, runtime: Runtime, key: str, day: date, payload: HabitValue):
    from app.domain.services.habit_stats import append_accumulator_value
    from app.infrastructure.database.repositories.habit_repo import HabitRepo

    async with runtime.sessions.begin() as db:
        row = await lock_habit(db, user, key)
        repo = HabitRepo(db)
        habit = await repo.get_habit(user, row.id)
        if habit.tracking_type == "boolean":
            raise HTTPException(422, "Эта привычка отмечается без числа")
        log = await repo.get_or_create_log(user, habit, day)
        if payload.add and habit.tracking_mode == "daily_accumulator":
            if (log.primary_value or 0) + payload.value > 2147483647:
                raise HTTPException(422, "Дневное значение слишком велико")
            append_accumulator_value(log, payload.value)
        else:
            log.primary_value = payload.value
            log.text_value = None
        log.status = "done"
        await repo.save_log(log)
    return {"ok": True}


class Clarification(Payload):
    original: str = Field(min_length=1, max_length=1000)
    question: str = Field(min_length=1, max_length=1000)
    answer: str = Field(min_length=1, max_length=1000)


async def require_ai(runtime, user):
    async with runtime.sessions() as db:
        enabled = await ProfileRepo(db).is_enabled(user, "ai")
    if not runtime.settings.groq_api_key or not enabled:
        raise HTTPException(422, "Подключите AI-помощник в настройках")


@router.post("/inbox/media")
async def capture_media(request: Request, user: Owner, runtime: Runtime):
    content_type = request.headers.get("content-type", "").split(";", 1)[0]
    images = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
    audio = {"audio/ogg", "audio/webm", "audio/mpeg", "audio/mp4", "audio/wav", "audio/x-m4a"}
    if content_type not in images and content_type not in audio:
        raise HTTPException(422, "Выберите фото JPEG, PNG, WebP, GIF или аудио")
    if content_type in audio:
        await require_ai(runtime, user)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 20 * 1024 * 1024:
            raise HTTPException(413, "Файл должен быть не больше 20 МБ")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Файл пуст")
    transcript = None
    if content_type in audio:
        transcript = await runtime.voice.transcribe(bytes(data), content_type)
        if not transcript:
            raise HTTPException(422, "Не удалось разобрать запись")
    async with runtime.sessions.begin() as db:
        repo = InboxRepo(db)
        if transcript:
            item = await repo.capture_text(user, transcript, InboxKind.VOICE_TRANSCRIPT)
        else:
            item = await repo.capture_image(user, None, "photo." + images[content_type], content_type, bytes(data))
    return {"id": item.id}


@router.post("/inbox/{item_id}/analysis")
async def analyze_inbox(user: Owner, runtime: Runtime, item_id: int):
    from app.infrastructure.database.repositories.project_repo import ProjectRepo

    await require_ai(runtime, user)
    async with runtime.sessions() as db:
        item = await InboxRepo(db).get(user, item_id)
        if not item or not item.content:
            raise HTTPException(404)
        projects = await ProjectRepo(db).list_active(user)
    return asdict(await runtime.task_analyzer.analyze(item.content, [project.name for project in projects]))


@router.post("/clarify")
async def clarify_task(user: Owner, runtime: Runtime, payload: Clarification):
    await require_ai(runtime, user)
    title = await runtime.task_analyzer.reformulate(payload.original, payload.question, payload.answer)
    return {"title": title[:1000]}


@router.post("/tasks/{task_id}/first-step")
async def first_step(user: Owner, runtime: Runtime, task_id: str):
    from uuid import UUID

    await require_ai(runtime, user)
    try:
        key = UUID(task_id)
    except ValueError:
        raise HTTPException(404) from None
    async with runtime.sessions() as db:
        result = await db.execute(text("""
            SELECT t.title, p.name FROM assistant.tasks t LEFT JOIN assistant.projects p ON p.id = t.project_id
            WHERE t.user_id = :user AND t.web_id = :key AND NOT t.is_archived
        """), {"user": user, "key": key})
        task = result.first()
    if not task:
        raise HTTPException(404)
    return {"step": await runtime.first_step.generate(task.title, task.name)}


@router.get("/capabilities")
async def capabilities(user: Owner, runtime: Runtime):
    async with runtime.sessions() as db:
        return {"ai": bool(runtime.settings.groq_api_key) and await ProfileRepo(db).is_enabled(user, "ai")}
