"""Tests des quatre agents métier : outils restreints et rédaction."""
import pytest
from sqlalchemy import select

import app.tools  # noqa: F401
from app import llm
from app.agents.workers import describe_tools, is_allowed, resolve_refs
from app.agents.workers.crm_agent import crm_agent_node
from app.agents.workers.email_agent import ALLOWED_TOOLS as EMAIL_TOOLS
from app.agents.workers.email_agent import email_agent_node
from app.agents.workers.report_agent import ALLOWED_TOOLS as REPORT_TOOLS
from app.agents.workers.report_agent import read_data, report_agent_node
from app.agents.workers.task_agent import task_agent_node
from app.db.models import Contact, EmailDraft, Report, Task
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent, Plan, Risk, Step
from app.tools.base import ToolError
from tests.tools.helpers import audit_events, make_request

DRAFT = {"to": "karim.haddad@exemple.com", "subject": "Réunion", "body": "Bonjour Karim"}


def _state(db, *steps, current=1, request_id="req-1"):
    make_request(db, request_id)
    db.commit()
    intent = Intent(intent="preparer_email", confidence=0.9, reasoning="t",
                    entities=Entities(description="Confirmer la réunion"))
    return {"request_id": request_id, "channel": "chat", "user_id": "u1", "raw_message": "demande",
            "history": [], "intent": intent, "plan": Plan(summary="s", steps=list(steps)),
            "current_step": current, "pending_approvals": [], "results": [], "error": None,
            "final_answer": None}


def test_perimetre_des_agents():
    assert is_allowed("tasks.create", ("tasks.",)) and not is_allowed("crm.get", ("tasks.",))
    assert is_allowed("tasks.list", REPORT_TOOLS) and not is_allowed("tasks.delete", REPORT_TOOLS)
    assert not is_allowed("crm.update", REPORT_TOOLS) and is_allowed("crm.search", REPORT_TOOLS)


def test_chaque_agent_ne_voit_que_ses_outils():
    email_tools = describe_tools(EMAIL_TOOLS)
    assert "email.draft" in email_tools and "email.send" in email_tools
    assert "tasks." not in email_tools and "crm." not in email_tools
    report_tools = describe_tools(REPORT_TOOLS)
    assert "reports.generate" in report_tools and "tasks.list" in report_tools
    assert "tasks.delete" not in report_tools and "crm.update" not in report_tools


def test_agent_taches_execute_ses_outils(db):
    result = task_agent_node(_state(db, Step(id=1, tool="tasks.create", args={"title": "A"})))
    assert result["plan"].steps[0].status == "done" and result["results"][0]["tool"] == "tasks.create"
    assert db.scalars(select(Task)).one().title == "A"


@pytest.mark.parametrize("node, step", [
    (task_agent_node, Step(id=1, tool="crm.search", args={"query": "Atlas"})),
    (crm_agent_node, Step(id=1, tool="tasks.create", args={"title": "Interdit"})),
    (email_agent_node, Step(id=1, tool="tasks.create", args={"title": "Interdit"})),
    (report_agent_node, Step(id=1, tool="tasks.create", args={"title": "Interdit"})),
    (report_agent_node, Step(id=1, tool="email.draft", args=DRAFT)),
])
def test_outil_hors_perimetre_refuse_sans_execution(db, node, step):
    result = node(_state(db, step))
    assert result["plan"].steps[0].status == "failed"
    assert "hors du périmètre" in result["plan"].steps[0].result["error"]
    assert db.scalars(select(Task)).all() == [] and db.scalars(select(EmailDraft)).all() == []
    assert audit_events(db) == []


def test_agent_crm_lit_et_refuse_de_modifier_sans_approbation(db):
    lecture = crm_agent_node(_state(db, Step(id=1, tool="crm.get", args={"record_id": 3})))
    assert lecture["plan"].steps[0].result["name"] == "Claire Dupont"
    db.rollback()
    args = {"record_type": "contact", "record_id": 3, "fields": {"status": "inactif"}}
    state = _state(db, Step(id=1, tool="crm.update", args=args, risk=Risk.HIGH), request_id="req-2")
    refus = crm_agent_node(state)
    assert refus["plan"].steps[0].status == "failed" and db.get(Contact, 3).status == "actif"


def test_agent_email_enregistre_le_brouillon_fourni_sans_appeler_le_llm(db):
    fake = FakeLLM()
    llm.set_llm(fake)
    result = email_agent_node(_state(db, Step(id=1, tool="email.draft", args=DRAFT)))
    assert result["plan"].steps[0].status == "done" and fake.calls == []
    assert db.scalars(select(EmailDraft)).one().body == "Bonjour Karim"


def test_agent_email_redige_le_contenu_manquant(db):
    fake = FakeLLM([{"subject": "Confirmation de la réunion", "body": "Bonjour,\n\nC'est confirmé."}])
    llm.set_llm(fake)
    step = Step(id=1, tool="email.draft", args={"to": "karim.haddad@exemple.com"}, risk=Risk.MEDIUM)
    result = email_agent_node(_state(db, step))
    draft = db.scalars(select(EmailDraft)).one()
    assert result["plan"].steps[0].status == "done"
    assert (draft.subject, draft.body) == ("Confirmation de la réunion", "Bonjour,\n\nC'est confirmé.")
    system, user = fake.calls[0][0]["content"], fake.calls[0][1]["content"]
    assert "email.draft" in system and "tasks.create" not in system and "crm." not in system
    assert "<demande>demande</demande>" in user and '"description": "Confirmer la réunion"' in user
    assert ("email_agent", "llm_call") in audit_events(db)


def test_agent_email_ne_redige_pas_apres_la_validation(db):
    """Un brouillon lié à une étape validée doit être complet avant la validation."""
    llm.set_llm(FakeLLM())
    state = _state(db, Step(id=1, tool="email.draft", args={"to": "karim.haddad@exemple.com"},
                            risk=Risk.MEDIUM),
                   Step(id=2, tool="email.send", args={"draft_id": "$1.draft_id"}, depends_on=[1],
                        risk=Risk.HIGH, status="approved"))
    result = email_agent_node(state)
    assert [step.status for step in result["plan"].steps] == ["failed", "failed"]
    assert "avant la validation" in result["plan"].steps[0].result["error"]
    assert db.scalars(select(EmailDraft)).all() == []


def test_agent_email_redaction_impossible(db):
    llm.set_llm(FakeLLM(["{", "{", "{"]))
    step = Step(id=1, tool="email.draft", args={"to": "karim.haddad@exemple.com"}, risk=Risk.MEDIUM)
    result = email_agent_node(_state(db, step))
    assert result["plan"].steps[0].status == "failed"
    assert "Rédaction" in result["plan"].steps[0].result["error"]


def test_agent_rapports_lit_les_donnees_et_ajoute_un_commentaire(db):
    task_agent_node(_state(db, Step(id=1, tool="tasks.create", args={"title": "A"})))
    db.rollback()
    fake = FakeLLM([{"commentary": "Une tâche suivie sur la période."}])
    llm.set_llm(fake)
    args = {"report_type": "taches", "period_start": "2026-01-01", "period_end": "2027-12-31"}
    state = _state(db, Step(id=1, tool="reports.generate", args=args), request_id="req-2")
    result = report_agent_node(state)
    report = db.scalars(select(Report)).one()
    assert result["plan"].steps[0].status == "done"
    assert "Une tâche suivie sur la période." in report.content_md
    assert '"taches": 1' in fake.calls[0][1]["content"]
    system = fake.calls[0][0]["content"]
    assert "reports.generate" in system and "lecture seule" in system and "tasks.delete" not in system
    assert audit_events(db, "tool:tasks.list") == [("tool:tasks.list", "tool_called")]


def test_agent_rapports_sans_commentaire_si_le_llm_echoue(db):
    llm.set_llm(FakeLLM(["{", "{", "{"]))
    args = {"report_type": "ventes", "period_start": "2026-01-01", "period_end": "2026-12-31"}
    result = report_agent_node(_state(db, Step(id=1, tool="reports.generate", args=args)))
    assert result["plan"].steps[0].status == "done"
    assert "# Rapport ventes" in db.scalars(select(Report)).one().content_md


def test_agent_rapports_en_lecture_seule(db):
    state = _state(db, Step(id=1, tool="reports.generate", args={}))
    with pytest.raises(ToolError, match="lecture seule"):
        read_data(state, "tasks.create", {"title": "Interdit"}, db)
    with pytest.raises(ToolError, match="lecture seule"):
        read_data(state, "crm.update", {"record_id": 3, "fields": {"status": "x"}}, db)
    assert db.scalars(select(Task)).all() == []


def test_resolution_des_references():
    plan = Plan(summary="s", steps=[
        Step(id=1, tool="crm.search", args={}, status="done",
             result={"results": [{"email": "a@exemple.com"}]}),
        Step(id=2, tool="email.draft", args={})])
    assert resolve_refs({"to": "$1.results.0.email", "subject": "s"}, plan) == {
        "to": "a@exemple.com", "subject": "s"}
    with pytest.raises(ToolError, match="introuvable"):
        resolve_refs({"to": "$1.results.3.email"}, plan)
