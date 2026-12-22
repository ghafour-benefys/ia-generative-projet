"""Tests des règles de forme du plan : outils permis par intention, longueur, doublons."""
import pytest
from sqlalchemy import select

import app.tools  # noqa: F401
from app import llm
from app.agents.plan_policy import ALLOWED_TOOLS, MAX_PLAN_STEPS, plan_policy_error
from app.agents.planner import plan_attempts, plan_with_retry
from app.db.models import EmailDraft
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent, IntentType, Plan, Step
from app.tools.base import REGISTRY
from tests.graph_helpers import events, request_row, submit

DRAFT = {"id": 1, "tool": "email.draft",
         "args": {"to": "julie.moreau@orion-tech.fr", "subject": "Merci", "body": "Bonjour"}}
SEND = {"id": 2, "tool": "email.send", "args": {"draft_id": "$1.draft_id"}}
DRAFT_INTENT = {"intent": "preparer_email", "confidence": 0.9, "entities": {
    "recipient_email": "julie.moreau@orion-tech.fr", "description": "Remercier pour l'accueil"}}
MESSAGE = "Prépare un mail pour julie.moreau@orion-tech.fr pour remercier pour l'accueil"


def _plan(*steps):
    return Plan(summary="s", steps=[Step(**step) for step in steps])


def _intent(intent, **entities):
    return Intent(intent=intent, confidence=0.9, entities=Entities(**entities))


def test_table_ne_contient_que_des_outils_du_registre_et_toutes_les_intentions():
    assert set(ALLOWED_TOOLS) == set(IntentType)
    assert set().union(*ALLOWED_TOOLS.values()) == set(REGISTRY)
    assert ALLOWED_TOOLS[IntentType.OTHER] == frozenset()


def test_envoi_non_demande_sur_un_brouillon_refuse():
    error = plan_policy_error(_plan(DRAFT, SEND), IntentType.PREPARE_EMAIL)
    assert "email.send" in error and "preparer_email" in error
    assert plan_policy_error(_plan(DRAFT), IntentType.PREPARE_EMAIL) is None
    assert plan_policy_error(_plan(DRAFT, SEND), IntentType.SEND_EMAIL) is None


@pytest.mark.parametrize("intent, tool", [
    ("creer_tache", "tasks.update"), ("creer_tache", "email.draft"),
    ("rechercher", "crm.update"), ("rechercher", "reports.generate"),
    ("generer_rapport", "email.send"), ("maj_enregistrement", "email.send"),
    ("envoyer_email", "tasks.create"), ("autre", "tasks.list")])
def test_outil_hors_de_l_intention_refuse(intent, tool):
    error = plan_policy_error(_plan({"id": 1, "tool": tool, "args": {}}), IntentType(intent))
    assert tool in error and intent in error


def test_plan_trop_long_refuse():
    steps = [{"id": n, "tool": "crm.search", "args": {"record_type": "contact", "query": f"q{n}"}}
             for n in range(1, MAX_PLAN_STEPS + 2)]
    assert "maximum" in plan_policy_error(_plan(*steps), IntentType.SEARCH)
    assert plan_policy_error(_plan(*steps[:MAX_PLAN_STEPS]), IntentType.SEARCH) is None


def test_etape_en_double_refusee_quel_que_soit_l_ordre_des_arguments():
    first = {"id": 1, "tool": "crm.search", "args": {"record_type": "contact", "query": "Atlas"}}
    same = {"id": 2, "tool": "crm.search", "args": {"query": "Atlas", "record_type": "contact"}}
    other = {"id": 2, "tool": "crm.search", "args": {"record_type": "contact", "query": "Nova"}}
    assert "en double" in plan_policy_error(_plan(first, same), IntentType.SEARCH)
    assert plan_policy_error(_plan(first, other), IntentType.SEARCH) is None


def test_plan_refuse_puis_replanifie_une_fois():
    fake = FakeLLM([{"summary": "s", "steps": [DRAFT, SEND]}, {"summary": "s", "steps": [DRAFT]}])
    llm.set_llm(fake)
    attempts = plan_attempts(_intent(**{**DRAFT_INTENT["entities"], "intent": "preparer_email"}),
                             MESSAGE, [])
    assert [[step.tool for step in plan.steps] for plan, _ in attempts] == [
        ["email.draft", "email.send"], ["email.draft"]]
    assert "email.send" in attempts[0][1] and attempts[1][1] is None
    assert "email.send" in fake.calls[1][1]["content"]


def test_plan_refuse_deux_fois_donne_une_erreur_claire():
    llm.set_llm(FakeLLM([{"summary": "s", "steps": [DRAFT, SEND]}] * 2))
    _, error = plan_with_retry(_intent(**{**DRAFT_INTENT["entities"], "intent": "preparer_email"}),
                               MESSAGE, [])
    assert error.startswith("Plan invalide après une replanification")
    assert "email.send" in error and "preparer_email" in error


def test_graphe_envoi_non_demande_corrige_par_la_replanification():
    llm.set_llm(FakeLLM([DRAFT_INTENT, {"summary": "s", "steps": [DRAFT, SEND]},
                         {"summary": "s", "steps": [DRAFT]}]))
    request_id = submit(MESSAGE)
    plan = request_row(request_id).plan
    assert [step["tool"] for step in plan["steps"]] == ["email.draft"]
    assert ("tool:email.send", "tool_called") not in events(request_id)


def test_graphe_envoi_non_demande_deux_fois_la_demande_echoue_sans_rien_executer():
    llm.set_llm(FakeLLM([DRAFT_INTENT] + [{"summary": "s", "steps": [DRAFT, SEND]}] * 2))
    request_id = submit(MESSAGE)
    row = request_row(request_id)
    assert row.status == "failed"
    assert "n'est pas permis" in row.final_answer and "email.send" in row.final_answer
    assert not any(event == "tool_called" for _, event in events(request_id))
    with session_scope() as db:
        assert db.scalars(select(EmailDraft)).all() == []


def test_graphe_etape_en_double_puis_plan_trop_long_la_demande_echoue():
    search = {"id": 1, "tool": "crm.search", "args": {"record_type": "contact", "query": "Atlas"}}
    double = {"summary": "s", "steps": [search, {**search, "id": 2}]}
    long = {"summary": "s", "steps": [
        {"id": n, "tool": "crm.search", "args": {"record_type": "contact", "query": "Atlas", "x": n}}
        for n in range(1, MAX_PLAN_STEPS + 2)]}
    llm.set_llm(FakeLLM([{"intent": "rechercher", "confidence": 0.9,
                          "entities": {"customer": "Atlas"}}, double, long]))
    request_id = submit("Trouve les coordonnées du client Atlas")
    assert request_row(request_id).status == "failed"
    assert not any(event == "tool_called" for _, event in events(request_id))
