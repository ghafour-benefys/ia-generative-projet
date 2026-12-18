"""Sécurité : un outil à risque élevé refuse de s'exécuter sans approbation valide."""
import pytest

import app.tools  # noqa: F401
from app.db.models import Contact, EmailDraft
from app.schemas import Risk
from app.tools.base import ApprovalRequiredError, execute
from tests.tools.helpers import approve, audit_events, make_request

UPDATE = {"record_type": "contact", "record_id": 3, "fields": {"status": "inactif"}}


@pytest.mark.parametrize("tool, args", [
    ("tasks.delete", {"task_id": 1}),
    ("crm.update", UPDATE),
    ("crm.delete", {"record_type": "contact", "record_id": 3}),
    ("email.send", {"draft_id": 1}),
])
def test_risque_eleve_refuse_sans_approbation(db, tool, args):
    request_id = make_request(db)
    with pytest.raises(ApprovalRequiredError):
        execute(tool, args, db, request_id=request_id, step_id=1)
    assert db.get(Contact, 3).status == "actif"
    assert audit_events(db) == [(f"tool:{tool}", "tool_failed")]


def test_refuse_sans_identifiant_de_demande(db):
    with pytest.raises(ApprovalRequiredError):
        execute("crm.update", UPDATE, db)


@pytest.mark.parametrize("status", ["pending", "rejected", "expired"])
def test_approbation_non_valide_refusee(db, status):
    request_id = make_request(db)
    approve(db, request_id, 1, "crm.update", UPDATE, status=status)
    with pytest.raises(ApprovalRequiredError):
        execute("crm.update", UPDATE, db, request_id=request_id, step_id=1)


def test_approbation_d_une_autre_etape_ou_demande_refusee(db):
    request_id = make_request(db)
    make_request(db, "req-2")
    approve(db, request_id, 1, "crm.update", UPDATE)
    with pytest.raises(ApprovalRequiredError):
        execute("crm.update", UPDATE, db, request_id=request_id, step_id=2)
    with pytest.raises(ApprovalRequiredError):
        execute("crm.update", UPDATE, db, request_id="req-2", step_id=1)


def test_arguments_modifies_apres_approbation_refuses(db):
    request_id = make_request(db)
    approve(db, request_id, 1, "crm.update", UPDATE)
    modifie = {**UPDATE, "fields": {"email": "pirate@ailleurs.io"}}
    with pytest.raises(ApprovalRequiredError, match="ne vaut plus"):
        execute("crm.update", modifie, db, request_id=request_id, step_id=1)
    assert db.get(Contact, 3).email == "claire.dupont@atlas-industries.fr"


def test_approbation_modifiee_acceptee(db):
    request_id = make_request(db)
    approve(db, request_id, 1, "crm.update", UPDATE, status="edited")
    assert execute("crm.update", UPDATE, db, request_id=request_id, step_id=1)["record_id"] == 3


def test_brouillon_vers_domaine_externe_exige_une_approbation(db):
    request_id = make_request(db)
    args = {"to": "client@autre.fr", "subject": "s", "body": "b"}
    with pytest.raises(ApprovalRequiredError):
        execute("email.draft", args, db, request_id=request_id, step_id=1)
    assert db.query(EmailDraft).count() == 0


def test_risque_releve_par_le_plan_exige_une_approbation(db):
    request_id = make_request(db)
    with pytest.raises(ApprovalRequiredError):
        execute("tasks.create", {"title": "A"}, db, request_id=request_id, step_id=1,
                min_risk=Risk.HIGH)
