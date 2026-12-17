"""Authenticated settings shared by the Mini App and the Telegram bot."""

from dataclasses import asdict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from fastapi import APIRouter, HTTPException
from httpx import HTTPError
from notion_client.errors import HTTPResponseError, RequestTimeoutError
from pydantic import Field, SecretStr
from sqlalchemy import text

from app.application.use_cases.project_mapping import ProjectMappingUseCase
from app.application.use_cases.setup import (
    DATE_TYPES,
    DESCRIPTION_TYPES,
    PROJECT_TYPES,
    STATUS_TYPES,
    TITLE_TYPES,
    SetupUseCase,
)
from app.domain.entities.manual_sync import SyncMode, SyncPreview
from app.domain.entities.notion_config import NotionConfig
from app.domain.exceptions import BotDomainError
from app.domain.value_objects.field_role import FieldRole
from app.infrastructure.database.repositories.config_repo import ConfigRepo
from app.infrastructure.database.repositories.profile_repo import ProfileRepo
from app.infrastructure.database.repositories.project_mapping_repo import ProjectMappingRepo
from app.infrastructure.database.repositories.project_repo import ProjectRepo
from app.infrastructure.database.repositories.task_repo import TaskRepo
from app.infrastructure.database.repositories.token_repo import TokenRepo
from app.infrastructure.notion.project_catalog import ProjectCatalog
from app.infrastructure.notion.project_fetcher import ProjectPageFetcher
from app.infrastructure.notion.schema_reader import SchemaReader
from app.infrastructure.notion.url_parser import extract_database_id
from app.infrastructure.sync.notion_sync import SyncPreviewChanged

from .assistant_api import Owner, Payload, Runtime

router = APIRouter(prefix="/api/assistant")


class NotionSource(Payload):
    database: str = Field(min_length=1, max_length=2048)
    token: SecretStr | None = None


class NotionSetup(NotionSource):
    title: str
    status: str
    done_values: list[str] = Field(default_factory=list, max_length=100)
    date: str | None = None
    project: str | None = None
    description: str | None = None
    export_existing: bool = False


class SyncConfirmation(Payload):
    create_count: int = Field(ge=0)
    update_count: int = Field(ge=0)
    archive_count: int = Field(ge=0)


class TimezoneSetting(Payload):
    timezone: str = Field(min_length=1, max_length=100)


class ProjectLink(Payload):
    page_id: str | None = Field(max_length=64)


def project_mapping(db):
    return ProjectMappingUseCase(
        ProjectRepo(db), ProjectMappingRepo(db), TaskRepo(db), ConfigRepo(db), ProjectPageFetcher()
    )


async def notion_schema(db, runtime, user, source):
    try:
        database = extract_database_id(source.database.lower())
        token = source.token.get_secret_value().strip() if source.token else ""
        if token:
            if len(token) > 512:
                raise HTTPException(422, "Проверьте токен интеграции Notion.")
        else:
            encrypted = await TokenRepo(db).get_token(user)
            if not encrypted:
                raise HTTPException(422, "Введите токен интеграции Notion.")
            token = runtime.encryption.decrypt(encrypted)
        async with runtime.notion_factory.create(token) as client:
            fields = await SchemaReader().read_schema(client, database)
    except BotDomainError as exc:
        raise HTTPException(422, str(exc)) from None
    except (HTTPResponseError, RequestTimeoutError, HTTPError):
        raise HTTPException(422, "Не удалось открыть базу Notion. Проверьте токен и доступ интеграции.") from None
    return database, token, fields


def validated_mappings(source, database, fields):
    by_name = {field.name: field for field in fields}
    for name, kinds in (
        (source.title, TITLE_TYPES), (source.status, STATUS_TYPES),
        (source.date, DATE_TYPES), (source.project, PROJECT_TYPES),
        (source.description, DESCRIPTION_TYPES),
    ):
        if name is not None and (name not in by_name or by_name[name].field_type not in kinds):
            raise HTTPException(422, "Проверьте сопоставление полей Notion.")
    if source.project is not None and not by_name[source.project].relation_is_external:
        raise HTTPException(422, "Поле проекта должно ссылаться на отдельную базу проектов.")
    status = by_name[source.status]
    done = list(dict.fromkeys(source.done_values))
    if status.field_type != "checkbox" and (not done or not set(done) <= set(status.options)):
        raise HTTPException(422, "Выберите значения статуса для выполненных задач.")
    return SetupUseCase.build_mappings({
        "mode": "replace_table", "database_id": database, "fields": [field.to_dict() for field in fields],
        "title_field": source.title, "status_field": source.status, "status_type": status.field_type,
        "done_values": done, "date_field": source.date, "project_field": source.project,
        "description_field": source.description,
    })


@router.get("/settings")
async def read_settings(user: Owner, runtime: Runtime):
    async with runtime.sessions.begin() as db:
        profile = await ProfileRepo(db).get_or_create(user)
        config = await ConfigRepo(db).get_active_config(user, include_pending=True)
        token_saved = bool(await TokenRepo(db).get_token(user))
    return {
        "features": sorted(profile.enabled_features),
        "timezone": profile.timezone,
        "notion": {
            "connected": bool(config and config.sync_ready and token_saved),
            "token_saved": token_saved,
            "database": config.database_id if config else None,
            "mappings": config.field_mappings if config else [],
            "last_synced": config.last_synced_at if config else None,
        },
    }


@router.put("/settings/timezone")
async def set_timezone(user: Owner, runtime: Runtime, payload: TimezoneSetting):
    try:
        ZoneInfo(payload.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Выберите часовой пояс из списка.") from None
    async with runtime.sessions.begin() as db:
        await ProfileRepo(db).set_timezone(user, payload.timezone)
    return {"timezone": payload.timezone}


@router.get("/settings/timezones")
def list_timezones(user: Owner, runtime: Runtime):
    return sorted(available_timezones())


@router.post("/settings/notion/schema")
async def read_schema(user: Owner, runtime: Runtime, payload: NotionSource):
    async with runtime.sessions() as db:
        database, _, fields = await notion_schema(db, runtime, user, payload)
    return {"database": database, "fields": [field.to_dict() for field in fields]}


@router.put("/settings/notion")
async def save_notion(user: Owner, runtime: Runtime, payload: NotionSetup):
    async with runtime.sync.user_lock(user), runtime.sessions.begin() as db:
        database, token, fields = await notion_schema(db, runtime, user, payload)
        mappings = validated_mappings(payload, database, fields)
        if payload.project:
            try:
                async with runtime.notion_factory.create(token) as client:
                    target = await ProjectCatalog.resolve(
                        client, NotionConfig(id=0, user_id=user, database_id=database, field_mappings=mappings)
                    )
                if target is None:
                    raise ValueError("Missing project catalog")
            except (BotDomainError, HTTPResponseError, RequestTimeoutError, HTTPError, ValueError):
                raise HTTPException(422, "Дай интеграции Notion доступ к связанной базе проектов.") from None
        repo = ConfigRepo(db)
        previous = await repo.get_active_config(user, include_pending=True)
        changed_database = previous is None or previous.database_id != database
        await repo.deactivate_all(user)
        config = await repo.save_config(user, database, mappings)
        new_project = config.get_mapping(FieldRole.PROJECT)
        old_project = previous.get_mapping(FieldRole.PROJECT) if previous and not changed_database else None
        if old_project and (new_project is None or old_project.extra_config != new_project.extra_config):
            await db.execute(text("""
                DELETE FROM assistant.project_notion_mappings WHERE config_id = :config
            """), {"config": config.id})
            await db.execute(text("""
                DELETE FROM assistant.removed_project_pages WHERE config_id = :config
            """), {"config": config.id})
        if changed_database:
            await db.execute(text("""
                UPDATE assistant.tasks
                SET notion_page_id = NULL, notion_last_synced_at = NULL,
                    notion_dirty = :export, notion_project_dirty = :export AND project_id IS NOT NULL
                WHERE user_id = :user AND NOT is_archived
            """), {"user": user, "export": payload.export_existing})
        await TokenRepo(db).save_token(user, runtime.encryption.encrypt(token))
        await ProfileRepo(db).set_feature(user, "notion", True)
    runtime.sync.schedule_sync(user)
    return {"connected": True}


@router.delete("/settings/notion")
async def disconnect_notion(user: Owner, runtime: Runtime):
    async with runtime.sync.user_lock(user), runtime.sessions.begin() as db:
        repo = ConfigRepo(db)
        config = await repo.get_active_config(user, include_pending=True)
        if config is not None:
            await repo.set_sync_ready(config.id, False)
        await TokenRepo(db).delete_token(user)
        await ProfileRepo(db).set_feature(user, "notion", False)
    return {"connected": False}


@router.get("/settings/notion/projects")
async def notion_projects(user: Owner, runtime: Runtime):
    async with runtime.sessions() as db:
        config = await ConfigRepo(db).get_active_config(user)
        encrypted = await TokenRepo(db).get_token(user)
        if config is None or not encrypted:
            raise HTTPException(409, "Подключите Notion.")
        try:
            async with runtime.notion_factory.create(runtime.encryption.decrypt(encrypted)) as client:
                result = await project_mapping(db).prepare(user, config.id, client)
        except (BotDomainError, HTTPResponseError, RequestTimeoutError, HTTPError, ValueError):
            raise HTTPException(422, "Проверьте поле «Проект» и доступ к базе проектов Notion.") from None
        links = await ProjectMappingRepo(db).list_for_config(config.id)
    return {"projects": result.projects, "pages": result.pages, "links": links, "config_id": config.id}


@router.put("/settings/notion/projects/{config_id}/{project_id}")
async def link_notion_project(user: Owner, runtime: Runtime, config_id: int, project_id: int, payload: ProjectLink):
    async with runtime.sync.user_lock(user), runtime.sessions.begin() as db:
        config = await ConfigRepo(db).get_active_config(user)
        encrypted = await TokenRepo(db).get_token(user)
        if config is None or config.id != config_id or not encrypted:
            raise HTTPException(409, "Подключение изменилось. Откройте настройки заново.")
        mapping = project_mapping(db)
        try:
            async with runtime.notion_factory.create(runtime.encryption.decrypt(encrypted)) as client:
                result = await mapping.prepare(user, config.id, client)
            await mapping.save_choice(user, config.id, project_id, payload.page_id, {page.id for page in result.pages})
            await mapping.apply(user, {project_id})
        except (BotDomainError, HTTPResponseError, RequestTimeoutError, HTTPError, ValueError):
            raise HTTPException(422, "Не удалось сопоставить проект. Проверьте доступ и другие сопоставления.") from None
    runtime.sync.schedule_sync(user)
    return {"ok": True}


@router.get("/settings/notion/sync/{mode}")
async def preview_sync(user: Owner, runtime: Runtime, mode: SyncMode):
    try:
        return asdict(await runtime.sync.preview_manual_sync(user, mode))
    except (BotDomainError, HTTPResponseError, RequestTimeoutError, HTTPError, RuntimeError):
        raise HTTPException(409, "Не удалось подготовить синхронизацию. Проверьте подключение Notion.") from None


@router.post("/settings/notion/sync/{mode}")
async def run_sync(user: Owner, runtime: Runtime, mode: SyncMode, confirmation: SyncConfirmation):
    try:
        expected = SyncPreview(mode, **confirmation.model_dump())
        return asdict(await runtime.sync.run_manual_sync(user, mode, expected=expected))
    except SyncPreviewChanged:
        raise HTTPException(409, "Задачи изменились. Обновите предпросмотр синхронизации.") from None
    except (BotDomainError, HTTPResponseError, RequestTimeoutError, HTTPError, RuntimeError):
        raise HTTPException(409, "Синхронизация не завершилась. Проверьте подключение Notion.") from None
