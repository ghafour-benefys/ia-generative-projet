"""Tests des outils email."""
import pytest

import app.tools  # noqa: F401
from app.db.models import EmailDraft
from app.tools.base import ToolArgsError, ToolExecutionError, execute
from tests.tools.helpers import approve, audit_events, make_request

DRAFT = {"to": "karim.haddad@exemple.com", "subject": "Réunion", "body": "Bonjour Karim"}


def test_email_draft(db):
    result = execute("email.draft", DRAFT, db, request_id="r1", step_id=1)
    draft = db.get(EmailDraft, result["draft_id"])
    assert (draft.to_address, draft.status, draft.request_id) == (DRAFT["to"], "brouillon", "r1")
    assert audit_events(db) == [("tool:email.draft", "tool_called")]


def test_email_draft_adresse_invalide(db):
    with pytest.raises(ToolArgsError):
        execute("email.draft", {**DRAFT, "to": "pas-une-adresse"}, db)


def test_email_send_avec_approbation(db):
    request_id = make_request(db)
    draft_id = execute("email.draft", DRAFT, db, request_id=request_id, step_id=1)["draft_id"]
    args = {"draft_id": draft_id}
    approve(db, request_id, 2, "email.send", args)
    result = execute("email.send", args, db, request_id=request_id, step_id=2)
    draft = db.get(EmailDraft, draft_id)
    assert result["status"] == "envoye" and draft.status == "envoye" and draft.sent_at is not None
    assert ("tool:email.send", "tool_called") in audit_events(db)


def test_email_send_deux_fois_refuse(db):
    request_id = make_request(db)
    draft_id = execute("email.draft", DRAFT, db)["draft_id"]
    approve(db, request_id, 2, "email.send", {"draft_id": draft_id})
    execute("email.send", {"draft_id": draft_id}, db, request_id=request_id, step_id=2)
    with pytest.raises(ToolExecutionError):
        execute("email.send", {"draft_id": draft_id}, db, request_id=request_id, step_id=2)
