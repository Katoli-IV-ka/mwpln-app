import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .assistant_api import router as assistant_router
from .assistant_webhooks import router as webhook_router
from .notion_settings import router as settings_router
from .shared_planner import ensure_user
from .database import ROOT, database_url, migrate, open_engine, production
from .catalog import catalogs
from .habits import habits, router as habit_router
from .projects import router as project_router
from .tasks.api import router
from .tasks.repository import tasks


@asynccontextmanager
async def lifespan(app):
    app.state.production = production()
    if app.state.production and not os.getenv("TELEGRAM_BOT_TOKEN"):
        raise RuntimeError("Production requires TELEGRAM_BOT_TOKEN")
    url = database_url()
    engine = open_engine(url)
    app.state.assistant = None
    app.state.engine = engine
    try:
        if engine.dialect.name == "sqlite":
            with engine.begin() as conn:
                migrate(conn)
        if os.getenv("PLAN_ASSISTANT_ENABLED") != "1":
            yield
            return
        from app.config import Settings
        from bot_runtime import start_assistant

        if url.get_backend_name() != "postgresql":
            raise RuntimeError("The integrated assistant requires PostgreSQL")
        settings = Settings(bot_token=os.environ["TELEGRAM_BOT_TOKEN"])
        if settings.public_url and not settings.telegram_webhook_secret:
            raise RuntimeError("PUBLIC_URL requires TELEGRAM_WEBHOOK_SECRET")
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT user_id FROM assistant.planner_cutover LIMIT 0")

        def prepare(user):
            with engine.begin() as conn:
                ensure_user(conn, user)

        async with start_assistant(settings, url, prepare, run_workers=bool(settings.public_url)) as runtime:
            app.state.assistant = runtime
            yield
    finally:
        engine.dispose()


def create_app():
    app = FastAPI(title="Plan App", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.include_router(router)
    app.include_router(project_router)
    app.include_router(habit_router)
    app.include_router(webhook_router)
    app.include_router(assistant_router)
    app.include_router(settings_router)

    @app.middleware("http")
    async def revalidate_app_files(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
            response.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"
        return response

    @app.get("/health/ready")
    def readiness(request: Request):
        try:
            with request.app.state.engine.connect() as conn:
                conn.execute(select(tasks).limit(0))
                conn.execute(select(catalogs).limit(0))
                conn.execute(select(habits).limit(0))
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable or migrations pending") from None
        return {"status": "ready"}

    @app.get("/")
    def home():
        return FileResponse(ROOT / "web" / "home.html")

    app.mount("/", StaticFiles(directory=ROOT / "web"), name="web")
    return app


app = create_app()
