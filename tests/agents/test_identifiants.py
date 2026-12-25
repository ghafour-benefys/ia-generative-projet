"""Identifiant imposé par le code quand le plan porte une référence inutilisable."""
import pytest

import app.tools  # noqa: F401
from app import llm
from app.agents.planner import impose_ids, validate_plan
from app.db.models import AuditLog, Contact, Task
from app.db.session import init_db, session_scope
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent, Plan, Step
from sqlalchemy import select
from tests.graph_helpers import approvals, decide_step, request_row, submit

SUPPRIME = "Supprime la tâche 5"


def _intent(record_id="5", record_type="tâche"):
    return Intent(intent="maj_enregistrement", confidence=0.9, entities=Entities(
        record_type=record_type, record_id=record_id, fields_to_update={"status": "supprimé"}))


def _plan(*steps):
    return Plan(summary="s", steps=list(steps))


def _impose(value, message, intent=None, tool="tasks.delete", name="task_id"):
    plan = _plan(Step(id=1, tool=tool, args={name: value}))
    fixed, corrections = impose_ids(plan, intent or _intent(), message)
    return fixed.steps[0].args[name], corrections


@pytest.mark.parametrize("value", ["$1", "$1.task_id", "$2.task_id", "$", "tâche 5", None, ""])
def test_identifiant_inutilisable_remplace_par_le_numero_de_la_demande(value):
    assert _impose(value, SUPPRIME) == (
        5, ({"step_id": 1, "arg": "task_id", "from": value, "to": 5},))


@pytest.mark.parametrize("tool, name, record_type, message", [
    ("tasks.update", "task_id", "tâche", "Modifie la tâche n° 5 : statut = termine, échéance 2026-12-30"),
    ("tasks.delete", "task_id", "tâche", "supprime la TACHE numéro 5."),
    ("crm.update", "record_id", "contact", "Passe le statut du contact 5 à inactif"),
    ("crm.delete", "record_id", "contact", "Supprime le client #5"),
])
def test_quatre_outils_qui_modifient(tool, name, record_type, message):
    assert _impose("$1", message, _intent(record_type=record_type), tool, name)[0] == 5


def test_identifiant_absent_des_arguments_complete():
    fixed, corrections = impose_ids(_plan(Step(id=1, tool="tasks.delete", args={})), _intent(), SUPPRIME)
    assert fixed.steps[0].args == {"task_id": 5} and corrections[0]["from"] is None


def test_numero_donne_en_reponse_a_la_question():
    assert _impose("$1", "Supprime une tâche\n5")[0] == 5


@pytest.mark.parametrize("message, record_id", [
    ("Supprime la tâche de Sara", "5"),                     # numéro absent
    (SUPPRIME, None),                                       # numéro non extrait
    (SUPPRIME, "6"),                                        # numéro extrait différent
    ("Supprime la tâche 5 ou la tâche 6", "5"),
    ("Supprime les tâches 5 et 6", "5"),
    ("Supprime les tâches 5, 6", "5"),
    ("Supprime la tâche 5 ou la 6", "5"),
    ("Supprime la tâche 55", "5"),
    ("Supprime la tâche 5.2", "5"),
    ("Supprime la tâche créée il y a 5 jours", "5"),
    ("Supprime la tâche « appeler le contact 5 »", "5"),    # numéro d'autre chose
    ("Supprime le contact 5", "5"),
])
def test_jamais_de_supposition(message, record_id):
    assert _impose("$1", message, _intent(record_id)) == ("$1", ())


@pytest.mark.parametrize("value", [5, "5", 7, "7"])
def test_un_numero_deja_present_n_est_pas_touche(value):
    assert _impose(value, SUPPRIME) == (value, ())


def test_reference_valide_entre_etapes_conservee():
    plan = _plan(Step(id=1, tool="tasks.list", args={}),
                 Step(id=2, tool="tasks.delete", args={"task_id": "$1.tasks.0.task_id"}, depends_on=[1]))
    assert impose_ids(plan, _intent(), SUPPRIME) == (plan, ())


def test_dependance_d_une_etape_a_elle_meme_retiree():
    plan = _plan(Step(id=1, tool="tasks.delete", args={"task_id": "$1.task_id"}, depends_on=[1]))
    assert impose_ids(plan, _intent(), SUPPRIME)[0].steps[0].depends_on == []


LISTE_APRES = {"id": 2, "tool": "tasks.list", "args": {"assignee": None, "status": "supprimé"}}


@pytest.mark.parametrize("value, depends_on, suite", [
    ("$1", [1], []), ("$1.id", [2], [Step(**LISTE_APRES)])])
def test_dependance_impossible_ecrite_par_le_modele_retiree(value, depends_on, suite):
    """Plans réels de qwen2.5:3b (2026-12-25) : l'étape dépend d'elle-même ou d'une étape suivante."""
    plan = _plan(Step(id=1, tool="tasks.delete", args={"task_id": value}, depends_on=depends_on), *suite)
    fixed, _ = impose_ids(plan, _intent(), SUPPRIME)
    assert fixed.steps[0].depends_on == [] and validate_plan(fixed) is None


def test_dependance_vers_une_etape_precedente_conservee():
    plan = _plan(Step(id=1, tool="tasks.list", args={}),
                 Step(id=2, tool="tasks.delete", args={"task_id": "$1"}, depends_on=[1]))
    assert impose_ids(plan, _intent(), SUPPRIME)[0].steps[1].depends_on == [1]


def test_autres_outils_inchanges():
    plan = _plan(Step(id=1, tool="crm.get", args={"record_type": "contact", "record_id": "$1"}))
    assert impose_ids(plan, _intent(), "Supprime le contact 5") == (plan, ())


# --- demande complète, avec le plan réellement écrit par qwen2.5:3b ---


def _soumettre(message, plan, record_id="5", record_type="tâche", essais=1):
    init_db()
    with session_scope() as db:
        db.add_all([Task(title=f"Tâche numéro {n}") for n in range(1, 7)])
    intent = {"intent": "maj_enregistrement", "confidence": 0.9, "entities": {
        "record_type": record_type, "record_id": record_id, "fields_to_update": {"status": "supprimé"}}}
    llm.set_llm(FakeLLM([intent] + [plan] * essais))
    return submit(message)


def _titres():
    with session_scope() as db:
        return [task.title for task in db.scalars(select(Task).order_by(Task.id))]


SUPPRESSION = {"summary": "s", "steps": [{"id": 1, "tool": "tasks.delete", "args": {"task_id": "$1"}}]}


def test_suppression_validee_supprime_la_bonne_tache_et_elle_seule():
    request_id = _soumettre(SUPPRIME, SUPPRESSION)
    assert request_row(request_id).status == "awaiting_approval"
    assert approvals(request_id)[0].args == {"task_id": 5} and len(_titres()) == 6
    decide_step(request_id, 1, "approve")
    assert request_row(request_id).status == "done"
    assert _titres() == [f"Tâche numéro {n}" for n in (1, 2, 3, 4, 6)]


def test_suppression_avec_le_plan_reel_du_modele():
    plan = {"summary": "s", "steps": [
        {"id": 1, "tool": "tasks.delete", "args": {"task_id": "$1"}, "depends_on": [1]}]}
    request_id = _soumettre(SUPPRIME, plan)
    assert request_row(request_id).status == "awaiting_approval"
    decide_step(request_id, 1, "approve")
    assert "Tâche numéro 5" not in _titres() and len(_titres()) == 5


def test_correction_journalisee_et_affichee():
    from app.api.audit import event_view

    request_id = _soumettre(SUPPRIME, SUPPRESSION)
    with session_scope() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.request_id == request_id,
                                                AuditLog.event == "plan_id_corrected")).one()
        view = event_view(row)
    assert row.payload == {"step_id": 1, "arg": "task_id", "from": "$1", "to": 5}
    assert view["label"] == "Identifiant imposé par le code"
    assert view["summary"] == "Identifiant imposé par le code : task_id de l'étape 1, $1 → 5."


def test_demande_ambigue_refusee_sans_action():
    request_id = _soumettre("Supprime la tâche 5 ou la tâche 6", SUPPRESSION, essais=2)
    assert request_row(request_id).status == "failed"
    assert approvals(request_id) == [] and len(_titres()) == 6


def test_modification_d_un_contact_avec_reference_inutilisable():
    plan = {"summary": "s", "steps": [{"id": 1, "tool": "crm.update", "args": {
        "record_type": "contact", "record_id": "$1", "fields": {"status": "inactif"}}}]}
    request_id = _soumettre("Passe le statut du contact 3 à inactif", plan, "3", "contact")
    decide_step(request_id, 1, "approve")
    with session_scope() as db:
        assert db.get(Contact, 3).status == "inactif" and db.get(Contact, 2).status != "inactif"


# --- modifier une tâche demande une validation humaine ---

MODIFIE = "Modifie la tâche 5 : statut = termine"


def _modification():
    return _soumettre(MODIFIE, {"summary": "s", "steps": [{"id": 1, "tool": "tasks.update", "args": {
        "task_id": 5, "fields": {"status": "termine"}}}]})


def _statut():
    with session_scope() as db:
        return db.get(Task, 5).status


def test_modification_de_tache_attend_la_validation_avec_avant_et_apres():
    from app.api.approvals import describe

    request_id = _modification()
    assert request_row(request_id).status == "awaiting_approval" and _statut() == "a_faire"
    with session_scope() as db:
        view = describe(db, approvals(request_id)[0])
    assert view["before"]["status"] == "a_faire" and view["deletion"] is False
    assert view["changes"] == [{"field": "statut", "before": "a_faire", "after": "termine"}]


@pytest.mark.parametrize("decision, statut", [("reject", "a_faire"), ("approve", "termine")])
def test_modification_de_tache_selon_la_decision(decision, statut):
    decide_step(_modification(), 1, decision)
    assert _statut() == statut
