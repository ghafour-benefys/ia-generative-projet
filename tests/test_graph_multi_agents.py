"""Graphe complet avec dispatcher et agents métier spécialisés."""
from sqlalchemy import select

from app import llm
from app.db.models import EmailDraft, Report, Task
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.graph import WORKERS, WORKERS_BY_PREFIX, build_graph, get_graph, route_after_dispatcher
from app.schemas import Plan, Step
from app.tools.base import REGISTRY
from tests.graph_helpers import decide_step, events, request_row, step_statuses, submit

INTENT = {"intent": "creer_tache", "confidence": 0.9, "reasoning": "t",
          "entities": {"title": "Suivi Atlas"}}


def test_noeuds_du_graphe_conformes_a_la_section_7_2():
    nodes = set(get_graph().get_graph().nodes) - {"__start__", "__end__"}
    assert nodes == {"router", "clarifier", "planner", "risk_gate", "approval", "dispatcher",
                     "task_agent", "crm_agent", "email_agent", "report_agent", "summarizer"}
    assert build_graph is not None and set(WORKERS) == set(WORKERS_BY_PREFIX.values())


def test_chaque_outil_du_registre_a_un_agent():
    assert {name.split(".")[0] for name in REGISTRY} == set(WORKERS_BY_PREFIX)


def test_dispatcher_choisit_l_agent_selon_le_prefixe():
    def state(tool, current=1):
        return {"plan": Plan(summary="s", steps=[Step(id=1, tool=tool, args={})]),
                "current_step": current}

    assert route_after_dispatcher(state("tasks.list")) == "task_agent"
    assert route_after_dispatcher(state("crm.get")) == "crm_agent"
    assert route_after_dispatcher(state("email.draft")) == "email_agent"
    assert route_after_dispatcher(state("reports.generate")) == "report_agent"
    assert route_after_dispatcher(state("tasks.list", current=None)) == "summarizer"


def test_plan_traverse_les_quatre_agents(plan_tous_outils):
    plan = {"summary": "s", "steps": [
        {"id": 1, "tool": "crm.search", "args": {"record_type": "contact", "query": "Nova"}},
        {"id": 2, "tool": "tasks.create", "args": {"title": "Suivi Nova"}, "depends_on": [1]},
        {"id": 3, "tool": "email.draft", "depends_on": [1],
         "args": {"to": "sara.benali@exemple.com", "subject": "Suivi", "body": "Bonjour Sara"}},
        {"id": 4, "tool": "reports.generate",
         "args": {"report_type": "taches", "period_start": "2026-01-01", "period_end": "2027-12-31"}}]}
    llm.set_llm(FakeLLM([INTENT, plan]))
    request_id = submit("Fais le suivi du client Nova")
    assert step_statuses(request_id) == {1: "done", 2: "done", 3: "done", 4: "done"}
    assert request_row(request_id).status == "done"
    with session_scope() as db:
        assert db.scalars(select(Task)).one().title == "Suivi Nova"
        assert db.scalars(select(EmailDraft)).one().status == "brouillon"
        assert "Commentaire simulé" in db.scalars(select(Report)).one().content_md
    actors = [actor for actor, event in events(request_id) if event == "tool_called"]
    assert actors == ["tool:crm.search", "tool:tasks.create", "tool:email.draft",
                      "tool:tasks.list", "tool:reports.generate"]
    assert ("report_agent", "llm_call") in events(request_id)


def test_agent_email_redige_dans_le_graphe():
    plan = {"summary": "s", "steps": [
        {"id": 1, "tool": "email.draft", "args": {"to": "sara.benali@exemple.com"}}]}
    llm.set_llm(FakeLLM([{**INTENT, "intent": "preparer_email", "entities": {
        "recipient_email": "sara.benali@exemple.com", "description": "Demander le compte rendu"}}, plan]))
    request_id = submit("Prépare un email à sara.benali@exemple.com pour demander le compte rendu")
    assert request_row(request_id).status == "done"
    assert ("email_agent", "llm_call") in events(request_id)
    with session_scope() as db:
        draft = db.scalars(select(EmailDraft)).one()
        assert draft.subject and draft.body and draft.status == "brouillon"


def test_email_au_client_trouve_dans_le_crm_exige_une_approbation():
    """Client nommé sans adresse : le code trouve le seul contact, le brouillon externe reste
    à risque élevé, et le résumé dit quel contact a été retenu."""
    request_id = submit("Prépare un email pour le client Atlas concernant le renouvellement du contrat")
    row = request_row(request_id)
    assert row.status == "awaiting_approval"
    assert [(step["tool"], step["risk"]) for step in row.plan["steps"]] == [("email.draft", "eleve")]
    assert row.plan["steps"][0]["args"]["to"] == "claire.dupont@atlas-industries.fr"
    assert ("router", "contact_resolved") in events(request_id)
    with session_scope() as db:
        assert db.scalars(select(EmailDraft)).all() == []
    decide_step(request_id, 1, "approve")
    assert step_statuses(request_id) == {1: "done"}
    assert "Claire Dupont (Atlas), claire.dupont@atlas-industries.fr" in request_row(request_id).final_answer
    with session_scope() as db:
        draft = db.scalars(select(EmailDraft)).one()
        assert draft.to_address == "claire.dupont@atlas-industries.fr" and draft.status == "brouillon"


def test_refus_avec_agents_specialises():
    request_id = submit("Envoie un email à karim.haddad@exemple.com pour confirmer la réunion")
    decide_step(request_id, 2, "reject")
    assert step_statuses(request_id) == {1: "done", 2: "rejected"}
    assert ("tool:email.send", "tool_called") not in events(request_id)
