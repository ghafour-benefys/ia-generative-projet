"""Tests du jeu d'évaluation et de `eval/run_eval.py`."""
import importlib.util
import sys
from pathlib import Path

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


def test_evaluation_avec_le_llm_simule_affiche_les_trois_mesures():
    scores = run_eval.evaluate(run_eval.load_dataset(run_eval.DATASET))
    text = run_eval.report(scores)
    assert scores.total == 80
    assert scores.plans == 60 and 0 < scores.plans_ok <= 60
    for label in ("Exactitude intention", "F1 des entités", "Détection des manques",
                  "Exactitude du plan",
                  "À VALIDER PAR L'HUMAIN"):
        assert label in text
    assert 0.0 < scores.intent_accuracy <= 1.0 and 0.0 < scores.entity_f1 <= 1.0


def test_calcul_du_f1():
    scores = run_eval.Scores()
    gold = {"title": "Relancer le client Atlas", "assignee": "Sara", "due_date": "RELATIVE:vendredi"}
    predicted = Entities(title="Relancer Atlas client", assignee="Karim", customer="Atlas")
    run_eval.score_entities(scores, gold, predicted)
    assert (scores.tp, scores.fp, scores.fn) == (1, 2, 2)
