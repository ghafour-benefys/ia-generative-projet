"""Évalue le routeur sur `eval/dataset.jsonl`.

Mesures : exactitude de l'intention, F1 des entités, détection des manques, exactitude du plan.
Usage : `python eval/run_eval.py [chemin_du_jeu]` (backend selon `LLM_BACKEND`).
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.tools  # noqa: E402,F401
from app.agents.planner import make_plan  # noqa: E402
from app.agents.router import detect_intent  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.llm import LLMOutputError  # noqa: E402
from app.schemas import Entities, Intent  # noqa: E402

DATASET = Path(__file__).parent / "dataset.jsonl"
FREE_TEXT_FIELDS = {"title", "description"}


@dataclass
class Scores:
    """Compteurs cumulés de l'évaluation."""

    total: int = 0
    intent_ok: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    incomplete: int = 0
    incomplete_detected: int = 0
    invalid_outputs: int = 0
    plans: int = 0
    plans_ok: int = 0
    intent_errors: list[str] = field(default_factory=list)

    @property
    def intent_accuracy(self) -> float:
        """Part des intentions correctes."""
        return self.intent_ok / self.total if self.total else 0.0

    @property
    def entity_f1(self) -> float:
        """F1 micro des entités, champ par champ."""
        precision = self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0
        recall = self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0
        return 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    @property
    def plan_accuracy(self) -> float:
        """Part des plans contenant les outils attendus, dans le bon ordre."""
        return self.plans_ok / self.plans if self.plans else 0.0

    @property
    def missing_detection(self) -> float:
        """Part des messages incomplets signalés comme tels."""
        return self.incomplete_detected / self.incomplete if self.incomplete else 0.0


def normalize(value: object) -> str:
    """Texte comparable : minuscules, sans accents ni ponctuation."""
    decomposed = unicodedata.normalize("NFD", str(value).lower())
    plain = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^\w@.]+", " ", plain).split())


def values_match(name: str, gold: object, predicted: object) -> bool:
    """Compare une valeur attendue et une valeur prédite pour un champ."""
    if isinstance(gold, str) and gold.startswith("RELATIVE:"):
        return bool(predicted)
    if isinstance(gold, dict):
        return isinstance(predicted, dict) and {k: normalize(v) for k, v in gold.items()} == {
            k: normalize(v) for k, v in predicted.items()}
    if name in FREE_TEXT_FIELDS:
        gold_tokens, predicted_tokens = set(normalize(gold).split()), set(normalize(predicted).split())
        union = gold_tokens | predicted_tokens
        return bool(union) and len(gold_tokens & predicted_tokens) / len(union) >= 0.5
    return normalize(gold) == normalize(predicted)


def score_entities(scores: Scores, gold: dict, predicted: Entities) -> None:
    """Met à jour vrais positifs, faux positifs et faux négatifs."""
    predicted_values = predicted.model_dump(mode="json")
    for name in Entities.model_fields:
        expected, got = gold.get(name), predicted_values.get(name)
        if expected and got and values_match(name, expected, got):
            scores.tp += 1
            continue
        scores.fn += 1 if expected else 0
        scores.fp += 1 if got else 0


def score_example(scores: Scores, example: dict, predicted: Intent | None) -> None:
    """Compare une prédiction à son annotation."""
    scores.total += 1
    incomplete = bool(example["missing_fields"])
    scores.incomplete += 1 if incomplete else 0
    if predicted is None:
        scores.invalid_outputs += 1
        scores.fn += len(example["entities"])
        scores.intent_errors.append(f"[sortie invalide] {example['message']}")
        return
    if predicted.intent.value == example["intent"]:
        scores.intent_ok += 1
    else:
        scores.intent_errors.append(
            f"[{example['intent']} -> {predicted.intent.value}] {example['message']}")
    score_entities(scores, example["entities"], predicted.entities)
    if incomplete and predicted.missing_fields:
        scores.incomplete_detected += 1


def score_plan(scores: Scores, example: dict, predicted: Intent | None) -> None:
    """Compare les outils du plan à ceux attendus (messages complets seulement)."""
    if not example["expected_tools"]:
        return
    scores.plans += 1
    if predicted is None or predicted.missing_fields:
        return
    try:
        tools = [step.tool for step in make_plan(predicted, example["message"], []).steps]
    except LLMOutputError:
        return
    scores.plans_ok += 1 if tools == example["expected_tools"] else 0


def load_dataset(path: Path) -> list[dict]:
    """Lit le jeu annoté, une ligne JSON par message."""
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def evaluate(examples: list[dict]) -> Scores:
    """Passe chaque message dans le routeur et cumule les mesures."""
    scores = Scores()
    for example in examples:
        try:
            predicted = detect_intent(example["message"], [])
        except LLMOutputError:
            predicted = None
        score_example(scores, example, predicted)
        score_plan(scores, example, predicted)
    return scores


def report(scores: Scores) -> str:
    """Met en forme les résultats."""
    lines = [
        f"Backend LLM            : {get_settings().llm_backend}",
        f"Messages évalués       : {scores.total}",
        f"Exactitude intention   : {scores.intent_accuracy:.1%} (cible 90 %)",
        f"F1 des entités         : {scores.entity_f1:.1%} (cible 80 %)",
        f"Détection des manques  : {scores.missing_detection:.1%} "
        f"({scores.incomplete_detected}/{scores.incomplete}, cible 85 %)",
        f"Exactitude du plan     : {scores.plan_accuracy:.1%} "
        f"({scores.plans_ok}/{scores.plans}, cible 80 %)",
        f"Sorties invalides      : {scores.invalid_outputs}",
        "ATTENTION : annotations du jeu À VALIDER PAR L'HUMAIN (voir eval/README.md).",
    ]
    if scores.intent_errors:
        lines.append("Erreurs d'intention :")
        lines.extend(f"  - {error}" for error in scores.intent_errors)
    return "\n".join(lines)


def main() -> None:
    """Point d'entrée en ligne de commande."""
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DATASET
    sys.stdout.reconfigure(encoding="utf-8")
    print(report(evaluate(load_dataset(path))))


if __name__ == "__main__":
    main()
