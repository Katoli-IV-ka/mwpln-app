from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from pydantic import BaseModel, Field

from backend.auth import owner
from . import day_order, repository
from backend import shared_planner as shared
from .schema import Task

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
Owner = Annotated[int, Depends(owner)]


@router.get("")
def list_tasks(request: Request, user: Owner):
    if request.app.state.assistant is not None:
        with request.app.state.engine.begin() as conn:
            shared.ensure_user(conn, user)
            return shared.tasks(conn, user)
    return repository.list_tasks(request.app.state.engine, user)


class MoveHomeBlock(BaseModel):
    day: date
    old: str = Field(min_length=1, max_length=60)
    name: str = Field(max_length=60)


@router.post("/home-block", status_code=204)
def move_home_block(request: Request, user: Owner, payload: MoveHomeBlock):
    if request.app.state.assistant is not None:
        raise HTTPException(409, "Обновите список блоков")
    tasks = repository.tasks
    with request.app.state.engine.begin() as conn:
        conn.execute(tasks.update().where(tasks.c.owner == user, tasks.c.homeBlock == payload.old,
                                           tasks.c.date == payload.day.isoformat())
                     .values(homeBlock=payload.name, version=tasks.c.version + 1))
    return Response(status_code=204)


@router.post("/day-order")
def move_day_task(request: Request, user: Owner, payload: day_order.DayMove):
    runtime = request.app.state.assistant
    try:
        with request.app.state.engine.begin() as conn:
            updated, date_changed = day_order.move(conn, user, payload, integrated=runtime is not None)
    except repository.VersionConflict:
        raise HTTPException(409, "План изменился. Обновите список и повторите.") from None
    if runtime is not None and date_changed:
        runtime.schedule_sync(user)
    return updated


@router.put("/{task_id}")
def save_task(request: Request, task_id: UUID, task: Task, user: Owner,
              version: Annotated[int, Header(ge=0, alias="X-Task-Version")]):
    try:
        if request.app.state.assistant is not None:
            with request.app.state.engine.begin() as conn:
                shared.ensure_user(conn, user)
                saved = shared.save_task(conn, user, str(task_id), version, task)
            request.app.state.assistant.schedule_sync(user)
            return saved
        return repository.save_task(request.app.state.engine, user, str(task_id), version, task)
    except repository.VersionConflict:
        raise HTTPException(409, "Задача изменилась. Откройте её ещё раз.") from None


@router.delete("/{task_id}", status_code=204)
def delete_task(request: Request, task_id: UUID, user: Owner,
                version: Annotated[int, Header(ge=1, alias="X-Task-Version")]):
    try:
        if request.app.state.assistant is not None:
            with request.app.state.engine.begin() as conn:
                shared.ensure_user(conn, user)
                shared.delete_task(conn, user, str(task_id), version)
            request.app.state.assistant.schedule_sync(user)
        else:
            repository.delete_task(request.app.state.engine, user, str(task_id), version)
    except repository.VersionConflict:
        raise HTTPException(409, "Задача изменилась. Обновите список перед удалением.") from None
    return Response(status_code=204)
