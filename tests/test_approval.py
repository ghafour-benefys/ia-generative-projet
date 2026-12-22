"""Validation humaine : blocage, approbation, redémarrage, refus, modification, expiration."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import llm
from app.agents.approval import DecisionError, decide, expire_stale_approvals
from app.db.models import Approval, Contact, EmailDraft, Task, utcnow
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.graph import close_graphs, resume_request
from app.schemas import ApprovalDecision
from tests.graph_helpers import approvals, decide_step, events, request_row, step_statuses, submit

ENVOI = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"
MAJ = "Passe le statut du contact 3 à inactif"
INTENT = {"intent": "maj_enregistrement", "confidence": 0.9, "reasoning": "maj",
          "entities": {"record_type": "contact", "record_id": "3",
                       "fields_to_update": {"status": "inactif"}}}


def _drafts():
    with session_scope() as db:
        return db.scalars(select(EmailDraft).order_by(EmailDraft.id)).all()


def _contact(record_id=3):
    with session_scope() as db:
        return db.get(Contact, record_id)


def test_email_send_reste_bloque_sans_decision():
    request_id = submit(ENVOI)
    assert request_row(request_id).status == "awaiting_approval"
    assert _drafts() == []
    pending = approvals(request_id)
    assert [(a.step_id, a.tool, a.status) for a in pending] == [(2, "email.send", "pending")]
    assert pending[0].args == {"draft_id": "$1.draft_id"} and pending[0].args_hash
    assert ("approval", "approval_requested") in events(request_id)
    assert not any(event == "tool_called" for _, event in events(request_id))


def test_email_send_s_execute_apres_approbation():
    request_id = submit(ENVOI)
    decide_step(request_id, 2, "approve")
    draft = _drafts()[0]
    assert (draft.status, draft.to_address) == ("envoye", "karim.haddad@exemple.com")
    assert draft.sent_at is not None
    assert request_row(request_id).status == "done" and step_statuses(request_id) == {1: "done", 2: "done"}
    journal = events(request_id)
    assert ("user:valideur", "approval_decided") in journal
    assert journal.index(("user:valideur", "approval_decided")) < journal.index(
        ("tool:email.send", "tool_called"))


def test_approbation_apres_redemarrage_du_graphe():
    """La demande en pause survit à la recréation du graphe et de son checkpointer (N5)."""
    request_id = submit(ENVOI)
    close_graphs()
    assert request_row(request_id).status == "awaiting_approval" and _drafts() == []
    decide_step(request_id, 2, "approve")
    assert _drafts()[0].status == "envoye" and request_row(request_id).status == "done"


def test_refus_l_email_ne_part_pas():
    request_id = submit(ENVOI)
    decide_step(request_id, 2, "reject", comment="pas maintenant")
    assert [d.status for d in _drafts()] == ["brouillon"]
    assert step_statuses(request_id) == {1: "done", 2: "rejected"}
    assert "pas maintenant" in request_row(request_id).plan["steps"][1]["result"]["error"]
    assert ("tool:email.send", "tool_called") not in events(request_id)


def test_refus_annule_les_etapes_dependantes(plan_tous_outils):
    plan = {"summary": "s", "steps": [
        {"id": 1, "tool": "crm.update", "args": {"record_type": "contact", "record_id": 3,
                                                 "fields": {"status": "inactif"}}},
        {"id": 2, "tool": "tasks.create", "args": {"title": "Prévenir le commercial"}, "depends_on": [1]},
        {"id": 3, "tool": "tasks.list", "args": {}, "depends_on": [2]},
        {"id": 4, "tool": "crm.search", "args": {"query": "Atlas"}}]}
    llm.set_llm(FakeLLM([INTENT, plan]))
    request_id = submit(MAJ)
    decide_step(request_id, 1, "reject")
    assert step_statuses(request_id) == {1: "rejected", 2: "rejected", 3: "rejected", 4: "done"}
    assert _contact().status == "actif"
    with session_scope() as db:
        assert db.scalars(select(Task)).all() == []
    assert request_row(request_id).status == "done"


def test_tout_refuse_statut_rejected_sans_aucune_execution():
    request_id = submit(MAJ)
    decide_step(request_id, 1, "reject")
    row = request_row(request_id)
    assert row.status == "rejected" and row.final_answer and _contact().status == "actif"
    assert not any(event == "tool_called" for _, event in events(request_id))


def test_modification_reprise_avec_les_arguments_corriges():
    request_id = submit(MAJ)
    corrige = {"record_type": "contact", "record_id": 3, "fields": {"status": "prospect"}}
    decide_step(request_id, 1, "edit", edited_args=corrige)
    assert _contact().status == "prospect"
    assert approvals(request_id)[0].status == "edited"
    assert request_row(request_id).plan["steps"][0]["args"] == corrige


def test_deux_approbations_la_reprise_attend_la_derniere():
    """Email vers un domaine externe : brouillon et envoi exigent chacun une approbation."""
    request_id = submit("Envoie un email à claire.dupont@atlas-industries.fr pour confirmer la livraison")
    assert [(a.step_id, a.tool) for a in approvals(request_id)] == [(1, "email.draft"), (2, "email.send")]
    decide_step(request_id, 1, "approve")
    assert request_row(request_id).status == "awaiting_approval" and _drafts() == []
    decide_step(request_id, 2, "approve")
    assert _drafts()[0].status == "envoye" and request_row(request_id).status == "done"


def test_brouillon_refuse_annule_l_envoi_meme_approuve():
    request_id = submit("Envoie un email à claire.dupont@atlas-industries.fr pour confirmer la livraison")
    decide_step(request_id, 2, "approve")
    decide_step(request_id, 1, "reject")
    assert step_statuses(request_id) == {1: "rejected", 2: "rejected"} and _drafts() == []
    assert request_row(request_id).status == "rejected"


def test_expiration_traitee_comme_un_refus():
    request_id = submit(MAJ)
    with session_scope() as db:
        approval = db.scalars(select(Approval)).one()
        approval.created_at = utcnow() - timedelta(hours=25)
    with session_scope() as db:
        to_resume = expire_stale_approvals(db)
    assert to_resume == [request_id]
    resume_request(request_id, "expired")
    assert approvals(request_id)[0].status == "expired"
    assert request_row(request_id).status == "rejected" and _contact().status == "actif"
    assert "expirée" in request_row(request_id).plan["steps"][0]["result"]["error"]


def test_approbation_recente_non_expiree():
    submit(MAJ)
    with session_scope() as db:
        assert expire_stale_approvals(db) == []


def test_decisions_invalides():
    request_id = submit(MAJ)
    approval_id = approvals(request_id)[0].id

    def tenter(**kwargs):
        with session_scope() as db:
            decide(db, approval_id, ApprovalDecision(step_id=1, **kwargs), "valideur")

    with pytest.raises(DecisionError, match="inconnue"):
        tenter(decision="valider")
    with pytest.raises(DecisionError, match="edited_args"):
        tenter(decision="edit")
    with pytest.raises(DecisionError, match="invalides"):
        tenter(decision="edit", edited_args={"record_type": "contact", "record_id": "abc", "fields": {}})
    tenter(decision="approve")
    with pytest.raises(DecisionError, match="déjà traitée"):
        tenter(decision="reject")
    with pytest.raises(LookupError):
        with session_scope() as db:
            decide(db, 9999, ApprovalDecision(step_id=1, decision="approve"), "valideur")
