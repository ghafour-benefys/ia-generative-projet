"""Tests du résumé par modèle de phrase (plan d'une seule étape, sans appel au LLM)."""
from sqlalchemy import select

from app import llm
from app.agents.summarizer import template_answer
from app.db.models import AuditLog
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.schemas import Plan, Step
from tests.graph_helpers import request_row, submit


def _plan(*steps):
    return Plan(summary="s", steps=list(steps))


def test_tache_creee_decrite_d_apres_le_resultat_de_l_outil():
    step = Step(id=1, tool="tasks.create", args={}, status="done",
                result={"task_id": 4, "title": "Appeler Atlas", "assignee": "Sara",
                        "due_date": "2026-03-06"})
    assert template_answer(_plan(step), None) == (
        "La tâche « Appeler Atlas » a été créée (n° 4), pour Sara, échéance le 2026-03-06.")


def test_refus_et_echec_expliques_sans_llm():
    refused = Step(id=1, tool="crm.update", args={}, status="rejected", result={"error": "Refusé"})
    failed = Step(id=1, tool="crm.update", args={}, status="failed",
                  result={"error": "contact 99 introuvable"})
    assert "refusée par le validateur" in template_answer(_plan(refused), None)
    assert "contact 99 introuvable" in template_answer(_plan(failed), None)


def test_pas_de_modele_hors_du_cas_a_une_etape():
    done = Step(id=1, tool="tasks.list", args={}, status="done", result={"count": 2, "tasks": []})
    other = Step(id=2, tool="email.send", args={}, status="done", result={"draft_id": 1})
    assert template_answer(None, None) is None
    assert template_answer(_plan(), None) is None
    assert template_answer(_plan(done, other), None) is None
    assert template_answer(_plan(done), "erreur") is None
    assert template_answer(_plan(Step(id=1, tool="email.send", args={}, status="done",
                                      result={"draft_id": 1})), None) is None


def test_graphe_une_etape_ne_sollicite_pas_le_llm_pour_le_resume():
    fake = FakeLLM()
    llm.set_llm(fake)
    request_id = submit("Crée une tâche : appeler le fournisseur")
    row = request_row(request_id)
    assert row.status == "done" and "a été créée (n° 1)" in row.final_answer
    with session_scope() as db:
        actors = db.scalars(select(AuditLog.actor).where(AuditLog.request_id == request_id,
                                                         AuditLog.event == "llm_call")).all()
    assert "summarizer" not in actors and "router" in actors
