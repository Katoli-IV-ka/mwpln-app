"""Project settings and the corresponding task snapshot."""
from typing import Annotated
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .auth import owner
from . import shared_planner as shared
from .catalog import catalogs, lock_catalog
from .tasks.repository import present, tasks

router = APIRouter(prefix="/api/projects", tags=["projects"])
Owner = Annotated[int, Depends(owner)]
Version = Annotated[int, Header(ge=0, alias="X-Project-Version")]


class Project(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=200)
    color: str = Field(pattern=r"^#[0-9a-f]{6}$")
    excludeStats: bool = False
    hidden: bool = False


def snapshot(conn, user, projects, version):
    query = sa.select(tasks).where(tasks.c.owner == user).order_by(tasks.c.seq.desc())
    return {"projects": projects, "version": version,
            "tasks": [present(row) for row in conn.execute(query).mappings()]}


@router.get("")
def read(request: Request, user: Owner):
    with request.app.state.engine.begin() as conn:
        if request.app.state.assistant is not None:
            shared.ensure_user(conn, user)
            return shared.snapshot(conn, user)
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        catalog = lock_catalog(conn, user)
        return snapshot(conn, user, catalog["projects"], catalog["version"])


def change(engine, user, version, key, project):
    with engine.begin() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        catalog = lock_catalog(conn, user)
        projects = catalog["projects"]
        old = next((p for p in projects if p["id"] == key), None)
        if version != catalog["version"] or (key and not old):
            raise HTTPException(409, "Список проектов изменился. Обновите страницу.")
        if project:
            if any(p["id"] != key and p["name"].casefold() == project.name.casefold() for p in projects):
                raise HTTPException(409, "Проект с таким названием уже существует")
            item = {"id": key or str(uuid4()), **project.model_dump()}
            if old:
                projects[projects.index(old)] = item
            else:
                projects.append(item)
        elif key == "inbox":
            raise HTTPException(422, "Входящие нельзя удалить")
        else:
            projects.remove(old)

        # The legacy API stores project names. The inbox always uses the empty string.
        if old and key != "inbox" and (not project or project.name != old["name"]):
            conn.execute(tasks.update().where(tasks.c.owner == user, tasks.c.project == old["name"])
                         .values(project=project.name if project else "", version=tasks.c.version + 1))
        conn.execute(catalogs.update().where(catalogs.c.owner == user)
                     .values(projects=projects, version=version + 1))
        return snapshot(conn, user, projects, version + 1)


def change_request(request, user, version, key, project):
    if request.app.state.assistant is None:
        return change(request.app.state.engine, user, version, key, project)
    with request.app.state.engine.begin() as conn:
        shared.ensure_user(conn, user)
        result = shared.change_project(conn, user, version, key, project)
    request.app.state.assistant.schedule_sync(user)
    return result


@router.post("")
def create(request: Request, user: Owner, version: Version, project: Project):
    return change_request(request, user, version, None, project)


@router.put("/{key}")
def update(request: Request, user: Owner, version: Version, key: str, project: Project):
    return change_request(request, user, version, key, project)


@router.delete("/{key}")
def remove(request: Request, user: Owner, version: Version, key: str):
    return change_request(request, user, version, key, None)
