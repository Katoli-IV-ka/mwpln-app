from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from uuid import uuid4

from aiohttp import ClientSession
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram import BaseMiddleware
from aiogram.types import Update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.infrastructure.crypto.token_encryption import TokenEncryption
from app.infrastructure.llm.client import LLMClient
from app.infrastructure.llm.first_step import FirstStepGenerator
from app.infrastructure.llm.task_content_generator import TaskContentGenerator
from app.infrastructure.llm.plan_processor import PlanProcessor
from app.infrastructure.llm.task_analyzer import TaskAnalyzer
from app.infrastructure.llm.voice_transcriber import VoiceTranscriber
from app.infrastructure.notion.client import NotionClientFactory
from app.infrastructure.notion.schema_reader import SchemaReader
from app.infrastructure.notion.project_fetcher import ProjectPageFetcher
from app.infrastructure.notion.project_updater import ProjectUpdater
from app.infrastructure.notion.task_creator import TaskCreator
from app.infrastructure.notion.task_fetcher import TaskFetcher
from app.infrastructure.notion.task_updater import TaskUpdater
from app.infrastructure.sync.notion_sync import NotionSync
from app.infrastructure.sync.scheduler import SyncScheduler
from app.infrastructure.sync.note_notion_sync import NoteNotionSync
from app.infrastructure.sync.note_sync_scheduler import NoteSyncScheduler
from app.infrastructure.scheduling.inbox_scheduler import InboxScheduler
from app.infrastructure.notion.note_creator import NoteNotionCreator
from app.infrastructure.notion.file_uploader import NotionFileUploader
from app.infrastructure.telegram.rich_messages import RichMessageClient
from app.transport.handlers import (
    capture,
    commands,
    habit_wizard,
    habits,
    inbox,
    note_notion_setup,
    input,
    plan,
    projects,
    profile,
    setup,
    start,
    sync,
    tasks,
)
from app.transport.middleware.db_session import DbSessionMiddleware
from app.transport.middleware.error_handler import ErrorHandlerMiddleware
from app.transport.middleware.logging_middleware import LoggingMiddleware
from app.transport.middleware.command_priority import CommandPriorityMiddleware

logger = logging.getLogger(__name__)


class PreparePlanner(BaseMiddleware):
    def __init__(self, prepare):
        self.prepare = prepare

    async def __call__(self, handler, event: Update, data):
        message = event.message or event.edited_message
        callback = event.callback_query
        if callback:
            message = callback.message
        if message is None or message.chat.type != "private":
            return None
        sender = callback.from_user if callback else message.from_user
        if sender:
            await asyncio.to_thread(self.prepare, sender.id)
        return await handler(event, data)


@dataclass
class BotRuntime:
    bot: Bot
    dispatcher: Dispatcher
    sync: NotionSync
    note_sync: NoteNotionSync
    plan_processor: PlanProcessor
    first_step: FirstStepGenerator
    task_analyzer: TaskAnalyzer
    voice: VoiceTranscriber
    sessions: async_sessionmaker
    settings: Settings
    loop: asyncio.AbstractEventLoop

    def schedule_sync(self, user: int) -> None:
        self.loop.call_soon_threadsafe(self.sync.schedule_sync, user)


@asynccontextmanager
async def start_assistant(settings, database_url, prepare, *, run_workers):
    async_url = database_url.set(drivername="postgresql+asyncpg")
    if sslmode := async_url.query.get("sslmode"):
        async_url = async_url.difference_update_query(["sslmode"]).update_query_dict({"ssl": sslmode})
    engine = create_async_engine(
        async_url,
        connect_args={"server_settings": {"search_path": "assistant,public"}},
        pool_pre_ping=True,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    # The app can run without an AI key. The optional AI actions report failures
    # through the bot's existing error handling until a key is configured.
    llm_key = settings.groq_api_key or "unconfigured-" + uuid4().hex
    encryption = TokenEncryption(settings.master_encryption_key)
    notion_factory = NotionClientFactory(
        timeout=settings.notion_timeout_seconds,
        notion_version=settings.notion_api_version,
    )
    schema_reader = SchemaReader()
    task_fetcher = TaskFetcher()
    task_updater = TaskUpdater()
    task_creator = TaskCreator()
    project_page_fetcher = ProjectPageFetcher()
    project_updater = ProjectUpdater()

    llm_client = LLMClient(api_key=llm_key, model=settings.llm_model)
    plan_processor = PlanProcessor(llm_client)
    first_step_generator = FirstStepGenerator(llm_client)
    task_content_generator = TaskContentGenerator(llm_client)
    task_analyzer = TaskAnalyzer(llm_client)
    voice_transcriber = VoiceTranscriber(
        api_key=llm_key,
        model=settings.voice_transcription_model,
    )

    notion_sync = NotionSync(
        session_factory=session_factory,
        encryption=encryption,
        notion_factory=notion_factory,
        task_fetcher=task_fetcher,
        task_creator=task_creator,
        task_updater=task_updater,
        project_updater=project_updater,
        enabled=settings.sync_enabled,
    )
    note_notion_sync = NoteNotionSync(
        session_factory=session_factory,
        encryption=encryption,
        notion_factory=notion_factory,
        creator=NoteNotionCreator(),
        uploader=NotionFileUploader(notion_version=settings.notion_api_version),
        enabled=settings.sync_enabled,
    )

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    dp.update.outer_middleware(LoggingMiddleware())
    dp.update.outer_middleware(ErrorHandlerMiddleware(retry_unexpected=True))
    dp.update.outer_middleware(PreparePlanner(prepare))
    # Make the update claim and its database writes atomic.
    dp.update.outer_middleware(DbSessionMiddleware(session_factory, telegram_updates=True))
    dp.message.outer_middleware(CommandPriorityMiddleware())

    dp.workflow_data.update(
        mini_app_url=settings.public_url,
        encryption=encryption,
        notion_factory=notion_factory,
        schema_reader=schema_reader,
        task_fetcher=task_fetcher,
        task_updater=task_updater,
        project_page_fetcher=project_page_fetcher,
        plan_processor=plan_processor,
        first_step_generator=first_step_generator,
        task_content_generator=task_content_generator,
        task_analyzer=task_analyzer,
        voice_transcriber=voice_transcriber,
        notion_sync=notion_sync,
        note_notion_sync=note_notion_sync,
    )

    # Регистрация роутеров: capture ловит любой текст без команды,
    # поэтому идёт последним.
    from app.transport.handlers.mini_app import create_router
    dp.include_router(create_router(settings.public_url))
    dp.include_router(start.router)
    dp.include_router(input.router)
    dp.include_router(setup.router)
    dp.include_router(projects.router)
    dp.include_router(tasks.router)
    dp.include_router(habits.router)
    dp.include_router(habit_wizard.router)
    dp.include_router(plan.router)
    dp.include_router(profile.router)
    dp.include_router(sync.router)
    dp.include_router(note_notion_setup.router)
    dp.include_router(inbox.router)
    dp.include_router(commands.router)
    dp.include_router(capture.router)

    scheduler = SyncScheduler(
        notion_sync=notion_sync,
        session_factory=session_factory,
        interval_seconds=settings.sync_poll_interval_seconds,
    )
    inbox_scheduler = InboxScheduler(
        bot=bot,
        session_factory=session_factory,
        interval_seconds=settings.reminder_poll_interval_seconds,
    )
    note_sync_scheduler = NoteSyncScheduler(
        note_notion_sync,
        session_factory,
        interval_seconds=settings.sync_poll_interval_seconds,
    )

    try:
        async with ClientSession() as rich_session:
            dp.workflow_data["rich_messages"] = RichMessageClient(settings.bot_token, rich_session)
            if settings.public_url:
                if not settings.bot_username:
                    settings.bot_username = (await bot.get_me()).username or ""
                await bot.set_webhook(
                    url=settings.telegram_webhook_url,
                    secret_token=settings.telegram_webhook_secret,
                    allowed_updates=dp.resolve_used_update_types(),
                )
            if run_workers:
                if settings.sync_enabled:
                    scheduler.start()
                    note_sync_scheduler.start()
                inbox_scheduler.start()
            yield BotRuntime(
                bot, dp, notion_sync, note_notion_sync, plan_processor, first_step_generator,
                task_analyzer, voice_transcriber, session_factory, settings, asyncio.get_running_loop(),
            )
    finally:
        await scheduler.stop()
        await notion_sync.stop()
        await note_sync_scheduler.stop()
        await inbox_scheduler.stop()
        await bot.session.close()
        await llm_client.close()
        await voice_transcriber.close()
        await engine.dispose()
        for router in dp.sub_routers:
            router._parent_router = None
