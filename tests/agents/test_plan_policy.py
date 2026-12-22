"""Règles de forme du plan : étape non permise retirée, plafonds, doublons.

Règle en vigueur (décision de l'humain du 2026-12-22) : une étape dont l'outil n'est pas permis
pour l'intention est retirée et journalisée ; la demande n'est refusée que si le plan restant est
vide ou si une étape restante dépendait de l'étape retirée.
"""
import pytest
from sqlalchemy import select

import app.tools  # noqa: F401
from app import llm
from app.agents.plan_policy import (ALLOWED_TOOLS, MAX_CALLS_MODIFYING_TOOL, MAX_STEPS,
                                    enforce_policy, limits_error)
from app.agents.planner import plan_attempts, plan_with_retry
from app.db.models import AuditLog, EmailDraft
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent, IntentType, Plan, Step
from app.tools.base import REGISTRY
from tests.graph_helpers import decide_step, events, request_row, submit

DRAFT = {"id": 1, "tool": "email.draft",
         "args": {"to": "julie.moreau@orion-tech.fr", "subject": "Merci", "body": "Bonjour"}}
SEND = {"id": 2, "tool": "email.send", "args": {"draft_id": "$1.draft_id"}, "depends_on": [1]}
DRAFT_INTENT = {"intent": "preparer_email", "confidence": 0.9, "entities": {
    "recipient_email": "julie.moreau@orion-tech.fr", "description": "Remercier pour l'accueil"}}
MESSAGE = "Prépare un mail pour julie.moreau@orion-tech.fr pour remercier pour l'accueil"
SEARCH = {"id": 1, "tool": "crm.search", "args": {"record_type": "contact", "query": "Atlas"}}
TASK = {"id": 2, "tool": "tasks.create", "args": {"title": "Relancer Atlas"}}


def _plan(*steps):
    return Plan(summary="s", steps=[Step(**step) for step in steps])


def _intent(intent, **entities):
    return Intent(intent=intent, confidence=0.9, entities=Entities(**entities))


def _tools(plan):
    return [step.tool for step in plan.steps]


def _update(n, status="inactif"):
    return {"id": n, "tool": "crm.update",
            "args": {"record_type": "contact", "record_id": n, "fields": {"status": status}}}


def test_table_ne_contient_que_des_outils_du_registre_et_toutes_les_intentions():
    assert set(ALLOWED_TOOLS) == set(IntentType) == set(MAX_STEPS)
    assert set().union(*ALLOWED_TOOLS.values()) == set(REGISTRY)
    assert ALLOWED_TOOLS[IntentType.OTHER] == frozenset()


# --- étape non permise : retirée, jamais exécutée ---

def test_envoi_non_demande_sur_un_brouillon_retire_du_plan():
    result = enforce_policy(_plan(DRAFT, SEND), IntentType.PREPARE_EMAIL)
    assert _tools(result.plan) == ["email.draft"] and result.error is None
    assert [step.tool for step in result.dropped] == ["email.send"]
    untouched = enforce_policy(_plan(DRAFT, SEND), IntentType.SEND_EMAIL)
    assert _tools(untouched.plan) == ["email.draft", "email.send"] and untouched.dropped == ()


@pytest.mark.parametrize("intent, tool", [
    ("creer_tache", "tasks.update"), ("creer_tache", "email.draft"),
    ("rechercher", "crm.update"), ("rechercher", "reports.generate"),
    ("generer_rapport", "email.send"), ("maj_enregistrement", "email.send"),
    ("envoyer_email", "tasks.create"), ("autre", "tasks.list")])
def test_plan_fait_uniquement_d_outils_non_permis_refuse(intent, tool):
    result = enforce_policy(_plan({"id": 1, "tool": tool, "args": {}}), IntentType(intent))
    assert result.plan.steps == [] and tool in result.error and intent in result.error


def test_etape_restante_qui_dependait_de_l_etape_retiree_refuse():
    dependent = {**TASK, "args": {"title": "Relancer", "assignee": "$1.results.0.name"},
                 "depends_on": [1]}
    result = enforce_policy(_plan(SEARCH, dependent), IntentType.CREATE_TASK)
    assert [step.tool for step in result.dropped] == ["crm.search"]
    assert "dépend de l'étape 1" in result.error


def test_etape_independante_gardee_quand_une_autre_est_retiree():
    result = enforce_policy(_plan(SEARCH, TASK), IntentType.CREATE_TASK)
    assert _tools(result.plan) == ["tasks.create"] and result.error is None
    assert result.plan.steps[0].id == 2


def test_outil_inconnu_non_retire_il_fait_refuser_le_plan_plus_loin():
    result = enforce_policy(_plan({"id": 1, "tool": "shell.run", "args": {}}), IntentType.SEARCH)
    assert _tools(result.plan) == ["shell.run"] and result.dropped == ()


# --- plafonds ---

@pytest.mark.parametrize("intent, tools", [
    ("creer_tache", ["tasks.create"]), ("preparer_email", ["crm.search", "email.draft"]),
    ("envoyer_email", ["crm.search", "email.draft", "email.send"]),
    ("generer_rapport", ["reports.generate"]), ("rechercher", ["crm.search", "crm.get"])])
def test_plus_long_plan_legitime_de_chaque_intention_accepte(intent, tools):
    steps = [{"id": n, "tool": tool, "args": {"n": n}} for n, tool in enumerate(tools, start=1)]
    assert len(tools) == MAX_STEPS[IntentType(intent)]
    assert limits_error(_plan(*steps), IntentType(intent)) is None


def test_plan_trop_long_pour_son_intention_refuse():
    steps = [{"id": 1, "tool": "crm.search", "args": {}}, {"id": 2, "tool": "crm.get", "args": {}},
             {"id": 3, "tool": "tasks.list", "args": {}}]
    error = limits_error(_plan(*steps), IntentType.SEARCH)
    assert "3 étapes" in error and "maximum" in error and "rechercher" in error


def test_meme_outil_appele_trop_de_fois_refuse():
    lists = [{"id": n, "tool": "tasks.list", "args": {"status": f"s{n}"}} for n in (1, 2)]
    assert "tasks.list" in limits_error(_plan(*lists), IntentType.SEARCH)
    assert "2 fois" in limits_error(_plan(*lists), IntentType.SEARCH)


def test_modifications_en_nombre_permises_jusqu_au_plafond():
    """6 modifications restent possibles : la règle « plus de 5 enregistrements » reste atteignable."""
    updates = [_update(n) for n in range(1, MAX_CALLS_MODIFYING_TOOL + 1)]
    assert limits_error(_plan(*updates), IntentType.UPDATE_RECORD) is None
    assert "maximum" in limits_error(_plan(*updates, _update(7)), IntentType.UPDATE_RECORD)


def test_etape_en_double_refusee_quel_que_soit_l_ordre_des_arguments():
    first = _update(1)
    same = {"id": 2, "tool": "crm.update",
            "args": {"fields": {"status": "inactif"}, "record_id": 1, "record_type": "contact"}}
    assert "en double" in limits_error(_plan(first, same), IntentType.UPDATE_RECORD)
    assert limits_error(_plan(first, _update(2)), IntentType.UPDATE_RECORD) is None


# --- planificateur ---

def test_etape_retiree_sans_replanification():
    fake = FakeLLM([{"summary": "s", "steps": [DRAFT, SEND]}])
    llm.set_llm(fake)
    attempts = plan_attempts(_intent(**{**DRAFT_INTENT["entities"], "intent": "preparer_email"}),
                             MESSAGE, [])
    assert len(attempts) == 1 and len(fake.calls) == 1
    assert _tools(attempts[0].plan) == ["email.draft"] and attempts[0].error is None
    assert [step.tool for step in attempts[0].dropped] == ["email.send"]


def test_plan_inutilisable_replanifie_une_fois():
    fake = FakeLLM([{"summary": "s", "steps": [SEND]}, {"summary": "s", "steps": [DRAFT]}])
    llm.set_llm(fake)
    attempts = plan_attempts(_intent(**{**DRAFT_INTENT["entities"], "intent": "preparer_email"}),
                             MESSAGE, [])
    assert [_tools(attempt.plan) for attempt in attempts] == [[], ["email.draft"]]
    assert "email.send" in attempts[0].error and attempts[1].error is None
    assert "email.send" in fake.calls[1][1]["content"]


def test_plan_inutilisable_deux_fois_donne_une_erreur_claire():
    llm.set_llm(FakeLLM([{"summary": "s", "steps": [SEND]}] * 2))
    _, error, _ = plan_with_retry(
        _intent(**{**DRAFT_INTENT["entities"], "intent": "preparer_email"}), MESSAGE, [])
    assert error.startswith("Plan invalide après une replanification")
    assert "email.send" in error and "preparer_email" in error


# --- graphe complet ---

def test_graphe_envoi_non_demande_retire_journalise_et_signale():
    llm.set_llm(FakeLLM([DRAFT_INTENT, {"summary": "s", "steps": [DRAFT, SEND]}]))
    request_id = submit(MESSAGE)
    assert [step["tool"] for step in request_row(request_id).plan["steps"]] == ["email.draft"]
    assert ("planner", "plan_step_dropped") in events(request_id)
    decide_step(request_id, 1, "approve")
    row = request_row(request_id)
    assert row.status == "done"
    assert "n'a pas été réalisée" in row.final_answer and "email.send" in row.final_answer
    assert ("tool:email.send", "tool_called") not in events(request_id)
    with session_scope() as db:
        assert [draft.status for draft in db.scalars(select(EmailDraft))] == ["brouillon"]
        dropped = db.scalars(select(AuditLog).where(AuditLog.event == "plan_step_dropped")).one()
        assert dropped.payload["tool"] == "email.send" and dropped.payload["step_id"] == 2


def test_graphe_plan_sans_aucune_etape_permise_la_demande_echoue_sans_rien_executer():
    llm.set_llm(FakeLLM([DRAFT_INTENT] + [{"summary": "s", "steps": [SEND]}] * 2))
    request_id = submit(MESSAGE)
    row = request_row(request_id)
    assert row.status == "failed"
    assert "email.send" in row.final_answer and "preparer_email" in row.final_answer
    assert not any(event == "tool_called" for _, event in events(request_id))
    with session_scope() as db:
        assert db.scalars(select(EmailDraft)).all() == []


def test_graphe_outil_trop_appele_puis_plan_trop_long_la_demande_echoue():
    double = {"summary": "s", "steps": [SEARCH, {**SEARCH, "id": 2}]}
    long = {"summary": "s", "steps": [SEARCH, {"id": 2, "tool": "crm.get", "args": {
        "record_type": "contact", "record_id": 3}}, {"id": 3, "tool": "tasks.list", "args": {}}]}
    llm.set_llm(FakeLLM([{"intent": "rechercher", "confidence": 0.9,
                          "entities": {"customer": "Atlas"}}, double, long]))
    request_id = submit("Trouve les coordonnées du client Atlas")
    assert request_row(request_id).status == "failed"
    assert not any(event == "tool_called" for _, event in events(request_id))
