"""Outils de gestion des tâches : base simulée, ou Trello selon `TASKS_CONNECTOR`."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors import registry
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


def read_tasks(db: Session) -> list[Task]:
    """Toutes les tâches de la source active."""
    remote = registry.tasks_client()
    return remote.all() if remote else list(db.scalars(select(Task).order_by(Task.id)))


def read_task(task_id: int, db: Session) -> Task | None:
    """Une tâche de la source active, ou `None`."""
    remote = registry.tasks_client()
    return remote.get(task_id) if remote else db.get(Task, task_id)


def _get(db: Session, task_id: int) -> Task:
    """Charge une tâche ou échoue clairement."""
    task = db.get(Task, task_id)
    if task is None:
        raise ToolExecutionError(f"Tâche {task_id} introuvable")
    return task


def create_task(args: TaskCreateArgs, db: Session) -> dict:
    """Crée une tâche."""
    remote = registry.tasks_client()
    if remote:
        return task_to_dict(remote.create(args.title, args.assignee, args.due_date, args.description))
    task = Task(title=args.title, assignee=args.assignee, due_date=args.due_date,
                description=args.description, request_id=db.info.get("request_id"))
    db.add(task)
    db.flush()
    return task_to_dict(task)


def list_tasks(args: TaskListArgs, db: Session) -> dict:
    """Liste les tâches, filtrées par responsable et statut."""
    if registry.tasks_client():
        wanted = (args.assignee or "").lower()
        found = [task_to_dict(task) for task in read_tasks(db)
                 if wanted in (task.assignee or "").lower() and args.status in (None, "", task.status)]
        return {"count": len(found), "tasks": found}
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
    remote = registry.tasks_client()
    if remote:
        old, new = remote.update(args.task_id, args.fields)
        return {"task_id": new.id, "before": task_to_dict(old), "after": task_to_dict(new)}
    task = _get(db, args.task_id)
    before = task_to_dict(task)
    for name, value in args.fields.items():
        setattr(task, name, date.fromisoformat(value) if name == "due_date" else value)
    db.flush()
    return {"task_id": task.id, "before": before, "after": task_to_dict(task)}


def delete_task(args: TaskDeleteArgs, db: Session) -> dict:
    """Supprime une tâche."""
    remote = registry.tasks_client()
    if remote:
        return {"deleted": task_to_dict(remote.delete(args.task_id))}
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
              args_schema=TaskUpdateArgs, risk=Risk.HIGH, handler=update_task))
register(Tool(name="tasks.delete", description="Supprime une tâche (task_id).",
              args_schema=TaskDeleteArgs, risk=Risk.HIGH, handler=delete_task))
