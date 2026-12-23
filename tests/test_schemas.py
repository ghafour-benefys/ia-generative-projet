"""Tests des contrats de données."""
from datetime import date

import pytest
from pydantic import ValidationError

from app.schemas import (ApprovalDecision, Entities, Intent, IntentType, Plan, Risk, Step,
                         compute_missing_fields)

PHRASES = [
    {"intent": "creer_tache", "confidence": 0.9, "reasoning": "tâche",
     "entities": {"title": "Relancer Atlas", "assignee": "Sara", "due_date": "2026-12-25"}},
    {"intent": "maj_enregistrement", "confidence": 0.8, "reasoning": "maj",
     "entities": {"record_type": "contact", "record_id": "3", "fields_to_update": {"status": "inactif"}}},
    {"intent": "envoyer_email", "confidence": 0.95, "reasoning": "email",
     "entities": {"recipient_email": "a@exemple.com", "description": "confirmer la réunion"}},
    {"intent": "generer_rapport", "confidence": 0.85, "reasoning": "rapport",
     "entities": {"report_type": "ventes", "period_start": "2026-11-01", "period_end": "2026-11-30"}},
    {"intent": "autre", "confidence": 0.7, "reasoning": "hors périmètre", "entities": {}},
]


@pytest.mark.parametrize("payload", PHRASES)
def test_cinq_phrases_donnent_cinq_intents_valides(payload):
    intent = Intent.model_validate(payload)
    assert isinstance(intent.intent, IntentType)


def test_intent_dates_converties():
    intent = Intent.model_validate(PHRASES[0])
    assert intent.entities.due_date == date(2026, 12, 25)


def test_intent_inconnue_refusee():
    with pytest.raises(ValidationError):
        Intent.model_validate({**PHRASES[0], "intent": "supprimer_tout"})


@pytest.mark.parametrize("confidence", [-0.1, 1.5])
def test_confiance_hors_bornes_refusee(confidence):
    with pytest.raises(ValidationError):
        Intent.model_validate({**PHRASES[0], "confidence": confidence})


def test_reasoning_trop_long_refuse():
    with pytest.raises(ValidationError):
        Intent.model_validate({**PHRASES[0], "reasoning": "x" * 301})


def test_step_valeurs_par_defaut():
    step = Step(id=1, tool="tasks.create", args={"title": "t"})
    assert step.status == "pending" and step.risk is None and step.depends_on == []


def test_plan_et_risque():
    plan = Plan(steps=[Step(id=1, tool="email.send", args={}, risk="eleve")], summary="s")
    assert plan.steps[0].risk is Risk.HIGH


def test_approval_decision():
    decision = ApprovalDecision(step_id=2, decision="edit", edited_args={"a": 1})
    assert decision.comment is None


@pytest.mark.parametrize("intent, entities, attendu", [
    (IntentType.CREATE_TASK, {}, ["title"]),
    (IntentType.CREATE_TASK, {"title": "t"}, []),
    (IntentType.UPDATE_RECORD, {"record_type": "contact"}, ["record_id", "fields_to_update"]),
    (IntentType.PREPARE_EMAIL, {"customer": "Atlas", "description": "d"}, ["recipient_email"]),
    (IntentType.PREPARE_EMAIL, {"recipient_email": "a@exemple.com", "description": "d"}, []),
    (IntentType.CREATE_TASK, {"title": "t", "date_text": "avant les vacances"}, ["due_date"]),
    (IntentType.CREATE_TASK, {"title": "t", "date_text": "vendredi", "due_date": "2026-12-25"}, []),
    (IntentType.PREPARE_EMAIL, {"description": "d"}, ["recipient_email"]),
    (IntentType.SEND_EMAIL, {"customer": "Atlas", "description": "d"}, ["recipient_email"]),
    (IntentType.GENERATE_REPORT, {"report_type": "ventes"}, ["period_start", "period_end"]),
    (IntentType.SEARCH, {}, ["description"]),
    (IntentType.OTHER, {}, []),
])
def test_champs_obligatoires_par_intention(intent, entities, attendu):
    assert compute_missing_fields(intent, Entities(**entities)) == attendu


def test_plan_borne_dans_le_schema_transmis_au_modele():
    """Le schéma lui-même borne les listes : le modèle ne peut pas énumérer des étapes sans fin."""
    from app.agents.plan_policy import MAX_STEPS
    from app.schemas import MAX_PLAN_STEPS, Plan

    schema = Plan.model_json_schema()
    assert schema["properties"]["steps"]["maxItems"] == MAX_PLAN_STEPS == max(MAX_STEPS.values())
    assert schema["$defs"]["Step"]["properties"]["depends_on"]["maxItems"] == MAX_PLAN_STEPS - 1

