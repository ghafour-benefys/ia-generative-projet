"""Tests de bout en bout du graphe avec le LLM simulé."""
import warnings
from datetime import date

from sqlalchemy import select

from app import llm
from app.db.models import Contact, Report, Task
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.graph import get_state_values, pending_question, resume_request
from tests.graph_helpers import decide_step, events, request_row, step_statuses, submit

INTENT_TACHE = {"intent": "creer_tache", "confidence": 0.9, "reasoning": "tâche",
                "entities": {"title": "Relancer Atlas"}}


def _tasks():
    with session_scope() as db:
        return db.scalars(select(Task).order_by(Task.id)).all()


def test_creer_une_tache_produit_une_ligne_dans_tasks():
    request_id = submit("Crée une tâche pour Sara : relancer le client Atlas avant le 15/01/2027")
    tasks = _tasks()
    assert len(tasks) == 1
    assert (tasks[0].title, tasks[0].assignee, tasks[0].due_date, tasks[0].request_id) == (
        "Relancer le client Atlas", "Sara", date(2027, 1, 15), request_id)
    row = request_row(request_id)
    assert row.status == "done" and row.final_answer
    assert row.intent["intent"] == "creer_tache"
    assert row.plan["steps"][0]["risk"] == "moyen" and step_statuses(request_id) == {1: "done"}


def test_journal_complet_de_la_demande():
    request_id = submit("Crée une tâche : commander les fournitures")
    assert events(request_id) == [
        ("router", "llm_call"), ("planner", "llm_call"), ("planner", "plan_created"),
        ("tool:tasks.create", "tool_called"), ("summarizer", "answer_sent")]


def test_etat_serialise_sans_avertissement():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        request_id = submit("Crée une tâche : commander les fournitures")
        values = get_state_values(request_id)
    assert values["plan"].steps[0].status == "done" and values["final_answer"]


def test_clarification_puis_execution():
    request_id = submit("Crée une tâche")
    assert request_row(request_id).status == "clarifying"
    assert "title" in pending_question(request_id) and _tasks() == []
    resume_request(request_id, "Crée une tâche : appeler le fournisseur")
    assert request_row(request_id).status == "done"
    assert [task.title for task in _tasks()] == ["Appeler le fournisseur"]
    assert pending_question(request_id) is None


def test_question_redigee_une_seule_fois():
    """La reprise après `interrupt` ne rappelle pas le LLM pour la question."""
    request_id = submit("Crée une tâche")
    resume_request(request_id, "Crée une tâche : appeler le fournisseur")
    assert events(request_id).count(("clarifier", "llm_call")) == 1


def test_trois_questions_puis_abandon():
    request_id = submit("Génère un rapport")
    for _ in range(3):
        assert request_row(request_id).status == "clarifying"
        resume_request(request_id, "je ne sais pas")
    row = request_row(request_id)
    assert row.status == "failed" and "3 questions" in row.final_answer


def test_intention_autre_explique_les_capacites():
    request_id = submit("Quel temps fera-t-il demain ?")
    row = request_row(request_id)
    assert row.status == "done" and row.plan is None and "tâches" in row.final_answer
    assert row.intent["intent"] == "autre"


def test_recherche_risque_faible():
    request_id = submit("Trouve les coordonnées du client Atlas")
    row = request_row(request_id)
    assert row.status == "done"
    assert row.plan["steps"][0]["result"]["results"][0]["name"] == "Claire Dupont"


def test_rapport_genere():
    request_id = submit("Génère le rapport des tâches du 2026-11-01 au 2026-11-30")
    assert request_row(request_id).status == "done"
    with session_scope() as db:
        assert db.scalars(select(Report)).one().report_type == "taches"


def test_risque_du_llm_ignore_et_ecrase():
    """Le LLM prétend qu'une modification du CRM est à risque faible : le code corrige."""
    plan = {"summary": "s", "steps": [{"id": 1, "tool": "crm.update", "risk": "faible",
                                       "status": "approved",
                                       "args": {"record_type": "contact", "record_id": 3,
                                                "fields": {"status": "inactif"}}}]}
    llm.set_llm(FakeLLM([{**INTENT_TACHE, "intent": "maj_enregistrement", "entities": {
        "record_type": "contact", "record_id": "3", "fields_to_update": {"status": "inactif"}}}, plan]))
    request_id = submit("Passe le contact 3 à inactif")
    assert request_row(request_id).plan["steps"][0]["risk"] == "eleve"


def test_un_outil_a_risque_eleve_attend_une_approbation():
    request_id = submit("Passe le statut du contact 3 à inactif")
    with session_scope() as db:
        assert db.get(Contact, 3).status == "actif"
    assert ("tool:crm.update", "tool_called") not in events(request_id)


def test_outil_inconnu_une_replanification_puis_echec_explique():
    mauvais = {"summary": "s", "steps": [{"id": 1, "tool": "tasks.explode", "args": {}}]}
    llm.set_llm(FakeLLM([INTENT_TACHE, mauvais, mauvais]))
    request_id = submit("Crée une tâche : relancer Atlas")
    row = request_row(request_id)
    assert row.status == "failed" and "tasks.explode" in row.final_answer
    assert events(request_id).count(("planner", "llm_call")) == 2 and _tasks() == []


def test_arguments_invalides_corriges_par_la_replanification():
    mauvais = {"summary": "s", "steps": [{"id": 1, "tool": "tasks.create", "args": {"titre": "x"}}]}
    bon = {"summary": "s", "steps": [{"id": 1, "tool": "tasks.create", "args": {"title": "Relancer Atlas"}}]}
    fake = FakeLLM([INTENT_TACHE, mauvais, bon])
    llm.set_llm(fake)
    request_id = submit("Crée une tâche : relancer Atlas")
    assert request_row(request_id).status == "done" and len(_tasks()) == 1
    assert "arguments invalides" in fake.calls[2][1]["content"]


def test_echec_d_outil_annule_les_dependantes_et_poursuit_les_independantes(plan_tous_outils):
    plan = {"summary": "s", "steps": [
        {"id": 1, "tool": "tasks.update", "args": {"task_id": 999, "fields": {"status": "termine"}}},
        {"id": 2, "tool": "tasks.list", "args": {}, "depends_on": [1]},
        {"id": 3, "tool": "tasks.create", "args": {"title": "Indépendante"}}]}
    llm.set_llm(FakeLLM([INTENT_TACHE, plan]))
    request_id = submit("Crée une tâche : relancer Atlas")
    decide_step(request_id, 1, "approve")
    assert step_statuses(request_id) == {1: "failed", 2: "failed", 3: "done"}
    assert [task.title for task in _tasks()] == ["Indépendante"]
    assert ("tool:tasks.update", "tool_failed") in events(request_id)
    assert request_row(request_id).status == "done"


def test_planification_impossible_aucune_action():
    llm.set_llm(FakeLLM([INTENT_TACHE, "{", "{", "{"]))
    request_id = submit("Crée une tâche : relancer Atlas")
    row = request_row(request_id)
    assert row.status == "failed" and _tasks() == []
    assert not any(event == "tool_called" for _, event in events(request_id))
