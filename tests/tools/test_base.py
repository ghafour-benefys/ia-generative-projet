"""Tests du registre et de l'exécution contrôlée."""
import pytest

import app.tools  # noqa: F401
from app.schemas import Risk
from app.tools.base import (REGISTRY, ToolArgsError, ToolExecutionError, UnknownToolError,
                            args_hash, effective_risk, execute)
from tests.tools.helpers import approve, audit_events, make_request

CATALOGUE = {
    "tasks.create": Risk.MEDIUM, "tasks.list": Risk.LOW, "tasks.update": Risk.HIGH,
    "tasks.delete": Risk.HIGH, "crm.search": Risk.LOW, "crm.get": Risk.LOW,
    "crm.update": Risk.HIGH, "crm.delete": Risk.HIGH, "email.draft": Risk.MEDIUM,
    "email.send": Risk.HIGH, "reports.generate": Risk.LOW,
}


def test_registre_contient_les_11_outils_avec_leur_risque():
    assert {name: tool.risk for name, tool in REGISTRY.items()} == CATALOGUE


def test_outil_inconnu(db):
    with pytest.raises(UnknownToolError):
        execute("tasks.explode", {}, db)
    assert audit_events(db) == [("tool:tasks.explode", "tool_failed")]


def test_arguments_invalides(db):
    with pytest.raises(ToolArgsError):
        execute("tasks.create", {"title": ""}, db)
    assert audit_events(db) == [("tool:tasks.create", "tool_failed")]


def test_echec_du_handler_journalise(db):
    request_id = make_request(db)
    args = {"task_id": 999, "fields": {"status": "termine"}}
    approve(db, request_id, 1, "tasks.update", args)
    with pytest.raises(ToolExecutionError):
        execute("tasks.update", args, db, request_id=request_id, step_id=1)
    assert audit_events(db) == [("tool:tasks.update", "tool_failed")]


def test_empreinte_stable_et_sensible():
    assert args_hash({"a": 1, "b": 2}) == args_hash({"b": 2, "a": 1})
    assert args_hash({"a": 1}) != args_hash({"a": 2})


def test_email_externe_toujours_risque_eleve():
    interne = {"to": "sara@exemple.com", "subject": "s", "body": "b"}
    externe = {"to": "client@autre.fr", "subject": "s", "body": "b"}
    assert effective_risk("email.draft", interne) is Risk.MEDIUM
    assert effective_risk("email.draft", externe) is Risk.HIGH
