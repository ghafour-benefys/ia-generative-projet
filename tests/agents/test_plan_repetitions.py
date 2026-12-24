"""Étape strictement répétée et filtre de statut inventé dans une liste de tâches.

Cas relevé avec le modèle `qwen2.5:3b` le 2026-12-24 sur « Liste les tâches de Sara » : le plan
contenait deux étapes `tasks.list` identiques, avant comme après la replanification, avec le
filtre `status: "all"` que personne n'avait demandé.

Règle : la répétition est d'abord signalée au modèle (replanification, comme avant). Si elle
persiste, le code retire l'étape répétée au lieu de faire échouer la demande. Un filtre de statut
qui ne figure ni dans la demande ni dans la base est retiré de la liste et journalisé.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.tools  # noqa: F401
from app import llm
from app.agents.grounding import clean_task_filters
from app.agents.plan_policy import REPEATED, drop_repeats, enforce_policy
from app.agents.planner import plan_attempts, plan_with_retry
from app.db.models import AuditLog, Task
from app.db.session import init_db, session_scope
from app.fake_llm import FakeLLM
from app.main import app
from app.schemas import Entities, Intent, IntentType, Plan, Step
from tests.graph_helpers import events, request_row, submit

MESSAGE = "Liste les tâches de Sara"
SEARCH_INTENT = {"intent": "rechercher", "confidence": 0.9, "entities": {"assignee": "Sara"}}
LIST = {"id": 1, "tool": "tasks.list", "args": {"assignee": "Sara", "status": "all"}}
REPEAT = {**LIST, "id": 2, "depends_on": [1]}
TWICE = {"summary": "Liste les tâches assignées à Sara.", "steps": [LIST, REPEAT]}
ONCE = {"summary": "Liste les tâches assignées à Sara.", "steps": [LIST]}
FIND = {"id": 1, "tool": "crm.search", "args": {"record_type": "contact", "query": "Atlas"}}
UPDATE_FROM_REPEAT = {"id": 3, "tool": "crm.update", "depends_on": [2], "args": {
    "record_type": "contact", "record_id": "$2.results.0.id", "fields": {"status": "inactif"}}}


def _plan(*steps):
    return Plan(summary="s", steps=[Step(**step) for step in steps])


def _intent(name="rechercher", **entities):
    return Intent(intent=name, confidence=0.9, entities=Entities(**entities))


def _tools(plan):
    return [step.tool for step in plan.steps]


def _tasks(*rows):
    """Crée des tâches (titre, responsable, statut) dans la base de test."""
    init_db()
    with session_scope() as db:
        db.add_all([Task(title=title, assignee=assignee, status=status)
                    for title, assignee, status in rows])


def _payloads(db, event):
    rows = db.scalars(select(AuditLog).where(AuditLog.event == event).order_by(AuditLog.id))
    return [row.payload for row in rows]


def _logged(event, db=None):
    """Contenu des événements de ce type, lus dans la session donnée ou dans une nouvelle."""
    if db is not None:
        return _payloads(db, event)
    with session_scope() as session:
        return _payloads(session, event)


# --- règle de forme : la première occurrence reste, les suivantes sont retirées ---

def test_repetitions_retirees_la_premiere_occurrence_reste():
    reordered = {"id": 2, "tool": "tasks.list", "args": {"status": "all", "assignee": "Sara"}}
    other = {"id": 3, "tool": "tasks.list", "args": {"assignee": "Karim"}}
    plan, repeated = drop_repeats(_plan(LIST, reordered, other))
    assert [step.id for step in plan.steps] == [1, 3]
    assert [step.id for step in repeated] == [2]


def test_plan_sans_repetition_inchange():
    plan = _plan(LIST, {"id": 2, "tool": "tasks.list", "args": {"assignee": "Karim"}})
    kept, repeated = drop_repeats(plan)
    assert kept == plan and repeated == ()


def test_regle_de_forme_ne_retire_une_repetition_que_sur_demande():
    first = enforce_policy(_plan(LIST, REPEAT), IntentType.SEARCH)
    replanned = enforce_policy(_plan(LIST, REPEAT), IntentType.SEARCH, drop_repeated=True)
    assert _tools(first.plan) == ["tasks.list", "tasks.list"] and first.dropped == ()
    assert _tools(replanned.plan) == ["tasks.list"] and replanned.error is None
    assert [step.id for step in replanned.dropped] == [2]


# --- planificateur : signaler d'abord, retirer ensuite ---

def test_repetition_d_abord_signalee_au_modele_qui_la_corrige():
    fake = FakeLLM([TWICE, ONCE])
    llm.set_llm(fake)
    attempts = plan_attempts(_intent(assignee="Sara"), MESSAGE, [])
    assert len(attempts) == 2 and "2 fois" in attempts[0].error
    assert "2 fois" in fake.calls[1][1]["content"]
    assert _tools(attempts[1].plan) == ["tasks.list"]
    assert attempts[1].error is None and attempts[1].dropped == ()


def test_repetition_qui_persiste_retiree_par_le_code():
    llm.set_llm(FakeLLM([TWICE, TWICE]))
    plan, error, dropped = plan_with_retry(_intent(assignee="Sara"), MESSAGE, [])
    assert error is None and _tools(plan) == ["tasks.list"]
    assert [step.id for step in dropped] == [2]


def test_meme_outil_avec_des_arguments_differents_toujours_refuse():
    other = {"id": 2, "tool": "tasks.list", "args": {"assignee": "Karim"}}
    llm.set_llm(FakeLLM([{"summary": "s", "steps": [LIST, other]}] * 2))
    _, error, dropped = plan_with_retry(_intent(assignee="Sara"), MESSAGE, [])
    assert error.startswith("Plan invalide après une replanification")
    assert "tasks.list" in error and "2 fois" in error and dropped == ()


def test_etape_qui_dependait_de_la_repetition_la_demande_echoue():
    steps = [FIND, {**FIND, "id": 2}, UPDATE_FROM_REPEAT]
    llm.set_llm(FakeLLM([{"summary": "s", "steps": steps}] * 2))
    intent = _intent("maj_enregistrement", record_type="contact", customer="Atlas",
                     fields_to_update={"status": "inactif"})
    _, error, _ = plan_with_retry(intent, "Passe le contact Atlas à inactif", [])
    assert error.startswith("Plan invalide après une replanification")
    assert "étape 3" in error and "dépend" in error


# --- filtre de statut d'une liste de tâches ---

def test_filtre_de_statut_invente_retire_et_journalise(db):
    cleaned = clean_task_filters(_plan(LIST), MESSAGE, db, "r1")
    assert cleaned.steps[0].args == {"assignee": "Sara"}
    assert _logged("invented_value_rejected", db) == [
        {"field": "status", "value": "all", "source": "plan", "step_id": 1}]


def test_filtre_de_statut_connu_de_la_base_conserve(db):
    db.add(Task(title="Rappeler Atlas", assignee="Sara", status="termine"))
    db.flush()
    plan = _plan({"id": 1, "tool": "tasks.list", "args": {"assignee": "Sara", "status": "termine"}})
    assert clean_task_filters(plan, MESSAGE, db) == plan
    assert _logged("invented_value_rejected", db) == []


def test_filtre_de_statut_ecrit_par_l_utilisateur_conserve(db):
    plan = _plan({"id": 1, "tool": "tasks.list", "args": {"status": "en_cours"}})
    assert clean_task_filters(plan, "Liste les tâches en cours de Sara", db) == plan


@pytest.mark.parametrize("step", [
    {"id": 1, "tool": "tasks.list", "args": {"assignee": "Sara"}},
    {"id": 1, "tool": "tasks.list", "args": {"status": None}},
    {"id": 1, "tool": "crm.update", "args": {"record_type": "contact", "record_id": 3,
                                             "fields": {"status": "all"}}},
])
def test_autres_etapes_et_filtre_absent_inchanges(db, step):
    plan = _plan(step)
    assert clean_task_filters(plan, MESSAGE, db) == plan
    assert _logged("invented_value_rejected", db) == []


# --- graphe complet : le cas relevé ---

def test_graphe_liste_repetee_avec_filtre_invente_executee_une_seule_fois():
    _tasks(("Rappeler Atlas", "Sara", "a_faire"), ("Envoyer le devis", "Sara", "termine"),
           ("Préparer le bilan", "Karim", "a_faire"))
    llm.set_llm(FakeLLM([SEARCH_INTENT, TWICE, TWICE]))
    request_id = submit(MESSAGE)
    row = request_row(request_id)
    assert row.status == "done"
    assert [(step["tool"], step["args"]) for step in row.plan["steps"]] == [
        ("tasks.list", {"assignee": "Sara"})]
    assert row.plan["steps"][0]["result"]["count"] == 2
    assert events(request_id).count(("tool:tasks.list", "tool_called")) == 1
    assert "n'a pas été réalisée" not in row.final_answer


def test_graphe_repetition_retiree_journalisee_avec_sa_raison():
    _tasks(("Rappeler Atlas", "Sara", "a_faire"))
    llm.set_llm(FakeLLM([SEARCH_INTENT, TWICE, TWICE]))
    submit(MESSAGE)
    assert _logged("plan_step_dropped") == [
        {"step_id": 2, "tool": "tasks.list", "args": {"assignee": "Sara"}, "reason": REPEATED,
         "repeated": True}]
    rejected = _logged("invented_value_rejected")
    assert rejected and all(item["field"] == "status" and item["value"] == "all"
                            for item in rejected)


def test_graphe_repetition_corrigee_par_le_modele_rien_n_est_retire():
    _tasks(("Rappeler Atlas", "Sara", "a_faire"))
    llm.set_llm(FakeLLM([SEARCH_INTENT, TWICE, ONCE]))
    request_id = submit(MESSAGE)
    assert request_row(request_id).status == "done"
    assert _logged("plan_step_dropped") == []


# --- écran : la répétition retirée se lit dans le raisonnement, pas dans la réponse ---

def test_ecran_repetition_retiree_visible_dans_le_raisonnement_seulement():
    _tasks(("Rappeler Atlas", "Sara", "a_faire"), ("Envoyer le devis", "Sara", "termine"))
    llm.set_llm(FakeLLM([SEARCH_INTENT, TWICE, TWICE]))
    request_id = submit(MESSAGE)
    with TestClient(app) as client:
        display = client.get(f"/requests/{request_id}").json()["display"]
        journal = client.get("/audit", params={"request_id": request_id}).json()
    assert display["answer"].startswith("2 tâche(s) trouvée(s)")
    assert "retirée" not in display["answer"] and "répétée" not in display["answer"]
    kinds = [notice["kind"] for notice in display["notices"]]
    assert "etape_repetee" in kinds and "valeur_rejetee" in kinds
    retiree = display["steps"][-1]
    assert retiree["state"] == "retirée" and retiree["tool"] == "tasks.list"
    assert retiree["detail"] == REPEATED
    dropped = next(event for event in journal if event["event"] == "plan_step_dropped")
    assert dropped["security"] == "etape_retiree" and "répétée" in dropped["summary"]
