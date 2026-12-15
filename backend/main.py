import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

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
    engine = open_engine(database_url())
    app.state.engine = engine
    try:
        if engine.dialect.name == "sqlite":
            with engine.begin() as conn:
                migrate(conn)
        yield
    finally:
        engine.dispose()


def create_app():
    app = FastAPI(title="Plan App", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.include_router(router)
    app.include_router(project_router)
    app.include_router(habit_router)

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
