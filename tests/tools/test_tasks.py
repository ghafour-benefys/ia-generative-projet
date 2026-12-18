"""Tests des outils de tâches."""
from datetime import date

from sqlalchemy import select

import app.tools  # noqa: F401
from app.db.models import Task
from app.tools.base import execute
from tests.tools.helpers import approve, audit_events, make_request


def test_tasks_create(db):
    result = execute("tasks.create", {"title": "Relancer Atlas", "assignee": "Sara",
                                      "due_date": "2026-12-25"}, db, request_id="r1", step_id=1)
    task = db.scalars(select(Task)).one()
    assert (task.title, task.assignee, task.due_date) == ("Relancer Atlas", "Sara", date(2026, 12, 25))
    assert task.request_id == "r1" and result["task_id"] == task.id
    assert audit_events(db) == [("tool:tasks.create", "tool_called")]


def test_tasks_list_filtre(db):
    execute("tasks.create", {"title": "A", "assignee": "Sara"}, db)
    execute("tasks.create", {"title": "B", "assignee": "Karim"}, db)
    result = execute("tasks.list", {"assignee": "sara"}, db)
    assert result["count"] == 1 and result["tasks"][0]["title"] == "A"
    assert execute("tasks.list", {"status": "termine"}, db)["count"] == 0
    assert audit_events(db, "tool:tasks.list") == [("tool:tasks.list", "tool_called")] * 2


def test_tasks_update(db):
    task_id = execute("tasks.create", {"title": "A"}, db)["task_id"]
    result = execute("tasks.update", {"task_id": task_id,
                                      "fields": {"status": "termine", "due_date": "2027-01-05"}}, db)
    assert result["before"]["status"] == "a_faire" and result["after"]["status"] == "termine"
    assert db.get(Task, task_id).due_date == date(2027, 1, 5)
    assert ("tool:tasks.update", "tool_called") in audit_events(db)


def test_tasks_delete_avec_approbation(db):
    request_id = make_request(db)
    task_id = execute("tasks.create", {"title": "A"}, db)["task_id"]
    args = {"task_id": task_id}
    approve(db, request_id, 2, "tasks.delete", args)
    result = execute("tasks.delete", args, db, request_id=request_id, step_id=2)
    assert result["deleted"]["title"] == "A" and db.get(Task, task_id) is None
    assert ("tool:tasks.delete", "tool_called") in audit_events(db)
