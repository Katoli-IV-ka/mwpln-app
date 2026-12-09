from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from backend.auth import owner
from . import repository
from .schema import Task

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
Owner = Annotated[int, Depends(owner)]


@router.get("")
def list_tasks(request: Request, user: Owner):
    return repository.list_tasks(request.app.state.engine, user)


@router.put("/{task_id}")
def save_task(request: Request, task_id: UUID, task: Task, user: Owner,
              version: Annotated[int, Header(ge=0, alias="X-Task-Version")]):
    try:
        return repository.save_task(request.app.state.engine, user, str(task_id), version, task)
    except repository.VersionConflict:
        raise HTTPException(409, "Задача изменилась. Откройте её ещё раз.") from None
