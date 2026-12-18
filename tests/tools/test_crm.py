"""Tests des outils CRM."""
import pytest

import app.tools  # noqa: F401
from app.db.models import Contact
from app.tools.base import ToolExecutionError, execute
from tests.tools.helpers import approve, audit_events, make_request


def test_crm_search(db):
    result = execute("crm.search", {"record_type": "contact", "query": "atlas"}, db)
    assert result["count"] == 1 and result["results"][0]["name"] == "Claire Dupont"
    assert audit_events(db) == [("tool:crm.search", "tool_called")]


def test_crm_get(db):
    result = execute("crm.get", {"record_type": "contact", "record_id": 1}, db)
    assert result["email"] == "sara.benali@exemple.com"
    assert audit_events(db) == [("tool:crm.get", "tool_called")]


def test_crm_type_inconnu(db):
    with pytest.raises(ToolExecutionError):
        execute("crm.get", {"record_type": "commande", "record_id": 1}, db)


def test_crm_update_avec_approbation(db):
    request_id = make_request(db)
    args = {"record_type": "contact", "record_id": 3, "fields": {"status": "inactif"}}
    approve(db, request_id, 1, "crm.update", args)
    result = execute("crm.update", args, db, request_id=request_id, step_id=1)
    assert result["before"]["status"] == "actif" and result["after"]["status"] == "inactif"
    assert db.get(Contact, 3).status == "inactif"
    assert audit_events(db) == [("tool:crm.update", "tool_called")]


def test_crm_delete_avec_approbation(db):
    request_id = make_request(db)
    args = {"record_type": "contact", "record_id": 4}
    approve(db, request_id, 1, "crm.delete", args)
    execute("crm.delete", args, db, request_id=request_id, step_id=1)
    assert db.get(Contact, 4) is None
    assert audit_events(db) == [("tool:crm.delete", "tool_called")]
