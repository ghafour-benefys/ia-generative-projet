"""Outils de gestion des tâches."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Task
from app.schemas import Risk
from app.tools.base import Tool, ToolExecutionError, register

UPDATABLE_FIELDS = {"title", "description", "assignee", "due_date", "status"}


class TaskCreateArgs(BaseModel):
    """Arguments de `tasks.create`."""

    title: str = Field(min_length=1)
    assignee: str | None = None
    due_date: date | None = None
    description: str | None = None


class TaskListArgs(BaseModel):
    """Arguments de `tasks.list`."""

    assignee: str | None = None
    status: str | None = None


class TaskUpdateArgs(BaseModel):
    """Arguments de `tasks.update`."""

    task_id: int
    fields: dict[str, str] = Field(min_length=1)


class TaskDeleteArgs(BaseModel):
    """Arguments de `tasks.delete`."""

    task_id: int


def task_to_dict(task: Task) -> dict:
    """Représentation sérialisable d'une tâche."""
    return {"task_id": task.id, "title": task.title, "description": task.description,
            "assignee": task.assignee, "status": task.status,
            "due_date": task.due_date.isoformat() if task.due_date else None}


def _get(db: Session, task_id: int) -> Task:
    """Charge une tâche ou échoue clairement."""
    task = db.get(Task, task_id)
    if task is None:
        raise ToolExecutionError(f"Tâche {task_id} introuvable")
    return task


def create_task(args: TaskCreateArgs, db: Session) -> dict:
    """Crée une tâche."""
    task = Task(title=args.title, assignee=args.assignee, due_date=args.due_date,
                description=args.description, request_id=db.info.get("request_id"))
    db.add(task)
    db.flush()
    return task_to_dict(task)


def list_tasks(args: TaskListArgs, db: Session) -> dict:
    """Liste les tâches, filtrées par responsable et statut."""
    query = select(Task).order_by(Task.id)
    if args.assignee:
        query = query.where(Task.assignee.ilike(f"%{args.assignee}%"))
    if args.status:
        query = query.where(Task.status == args.status)
    tasks = [task_to_dict(t) for t in db.scalars(query)]
    return {"count": len(tasks), "tasks": tasks}


def update_task(args: TaskUpdateArgs, db: Session) -> dict:
    """Modifie les champs autorisés d'une tâche."""
    unknown = set(args.fields) - UPDATABLE_FIELDS
    if unknown:
        raise ToolExecutionError(f"Champs non modifiables : {sorted(unknown)}")
    task = _get(db, args.task_id)
    before = task_to_dict(task)
    for name, value in args.fields.items():
        setattr(task, name, date.fromisoformat(value) if name == "due_date" else value)
    db.flush()
    return {"task_id": task.id, "before": before, "after": task_to_dict(task)}


def delete_task(args: TaskDeleteArgs, db: Session) -> dict:
    """Supprime une tâche."""
    task = _get(db, args.task_id)
    deleted = task_to_dict(task)
    db.delete(task)
    db.flush()
    return {"deleted": deleted}


register(Tool(name="tasks.create", description="Crée une tâche (title, assignee, due_date, description).",
              args_schema=TaskCreateArgs, risk=Risk.MEDIUM, handler=create_task))
register(Tool(name="tasks.list", description="Liste les tâches, filtre optionnel assignee et status.",
              args_schema=TaskListArgs, risk=Risk.LOW, handler=list_tasks))
register(Tool(name="tasks.update", description="Modifie une tâche (task_id, fields).",
              args_schema=TaskUpdateArgs, risk=Risk.MEDIUM, handler=update_task))
register(Tool(name="tasks.delete", description="Supprime une tâche (task_id).",
              args_schema=TaskDeleteArgs, risk=Risk.HIGH, handler=delete_task))
