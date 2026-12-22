"""Tests du jeu d'évaluation et de `eval/run_eval.py`."""
import importlib.util
import sys
from pathlib import Path

from app import llm
from app.fake_llm import FakeLLM
from app.schemas import Entities, IntentType

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run_eval", ROOT / "eval" / "run_eval.py")
run_eval = importlib.util.module_from_spec(spec)
sys.modules["run_eval"] = run_eval
spec.loader.exec_module(run_eval)


def test_jeu_de_donnees_conforme():
    examples = run_eval.load_dataset(run_eval.DATASET)
    assert len(examples) == 80
    assert {e["intent"] for e in examples} == {i.value for i in IntentType}
    assert sum(1 for e in examples if e["missing_fields"]) == 12
    assert sum(1 for e in examples if e["intent"] == "autre") == 8
    for example in examples:
        assert set(example) == {"message", "intent", "entities", "missing_fields", "expected_tools"}
        assert set(example["entities"]) <= set(Entities.model_fields)


def test_evaluation_avec_le_llm_simule_affiche_les_mesures():
    result = run_eval.evaluate(run_eval.load_dataset(run_eval.DATASET))
    text = run_eval.report(result)
    raw, validated, plan = result.raw, result.validated, result.plan
    assert raw.total == validated.total == 80
    assert raw.incomplete == 12 and raw.complete == 60
    assert plan.expected == 60 and 0 < plan.final_ok <= plan.attempted <= 60
    for label in ("Exactitude intention", "F1 des entités", "Détection des manques",
                  "sortie brute", "après validation", "Clarifications à tort",
                  "Plan retenu correct", "Premier plan du modèle correct",
                  "À VALIDER PAR L'HUMAIN"):
        assert label in text
    assert 0.0 < raw.intent_accuracy <= 1.0 and 0.0 < validated.entity_f1 <= 1.0
    assert len(result.rows) == 80 and {"raw_missing", "missing", "final_tools"} <= set(result.rows[0])


def _example(message, intent, entities, missing, tools):
    return {"message": message, "intent": intent, "entities": entities,
            "missing_fields": missing, "expected_tools": tools}


def test_sortie_brute_et_sortie_validee_notees_separement():
    """Un prénom mis comme adresse : complet pour le modèle, manquant après validation."""
    llm.set_llm(FakeLLM([{"intent": "envoyer_email", "confidence": 0.9, "entities": {
        "recipient_email": "Bertrand", "description": "Confirmer la réunion"}}]))
    example = _example("Envoie un email à Bertrand pour confirmer la réunion", "envoyer_email",
                       {"description": "Confirmer la réunion"}, ["recipient_email"], [])
    result = run_eval.evaluate([example])
    assert (result.raw.incomplete_detected, result.validated.incomplete_detected) == (0, 1)
    assert (result.raw.fp, result.validated.fp) == (1, 0)
    assert result.rows[0]["raw_clarified"] is False and result.rows[0]["clarified"] is True


def test_destinataire_retrouve_dans_les_contacts_est_compte():
    llm.set_llm(FakeLLM([{"intent": "envoyer_email", "confidence": 0.9, "entities": {
        "recipient_email": "Karim", "description": "Confirmer"}}]))
    example = _example("Envoie un email à Karim pour confirmer", "envoyer_email",
                       {"description": "Confirmer"}, ["recipient_email"], [])
    result = run_eval.evaluate([example], with_plan=False)
    assert result.resolved_recipients == 1 and result.rows[0]["recipient_resolved"] is True
    assert result.validated.incomplete_detected == 0


def test_plan_note_a_part_premier_plan_et_plan_retenu():
    draft = {"id": 1, "tool": "email.draft", "args": {
        "to": "julie.moreau@orion-tech.fr", "subject": "Merci", "body": "Bonjour"}}
    send = {"id": 2, "tool": "email.send", "args": {"draft_id": "$1.draft_id"}}
    llm.set_llm(FakeLLM([
        {"intent": "preparer_email", "confidence": 0.9, "entities": {
            "recipient_email": "julie.moreau@orion-tech.fr", "description": "Remercier"}},
        {"summary": "s", "steps": [draft, send]}, {"summary": "s", "steps": [draft]},
        {"intent": "creer_tache", "confidence": 0.9, "entities": {}}]))
    examples = [_example("Prépare un mail pour julie.moreau@orion-tech.fr pour remercier",
                         "preparer_email", {"recipient_email": "julie.moreau@orion-tech.fr"}, [],
                         ["email.draft"]),
                _example("Ajoute une tâche : appeler Nova", "creer_tache",
                         {"title": "Appeler Nova"}, [], ["tasks.create"])]
    plan = run_eval.evaluate(examples).plan
    assert (plan.expected, plan.attempted) == (2, 1)
    assert (plan.first_ok, plan.final_ok, plan.replanned, plan.rejected) == (0, 1, 1, 0)
    assert plan.plan_accuracy == 1.0


def test_calcul_du_f1():
    scores = run_eval.Scores()
    gold = {"title": "Relancer le client Atlas", "assignee": "Sara", "due_date": "RELATIVE:vendredi"}
    predicted = Entities(title="Relancer Atlas client", assignee="Karim", customer="Atlas")
    run_eval.score_entities(scores, gold, predicted)
    assert (scores.tp, scores.fp, scores.fn) == (1, 2, 2)
