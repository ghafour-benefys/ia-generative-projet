"""Évalue le routeur et le planificateur sur un jeu annoté.

Deux séries de mesures côte à côte pour le routeur : la sortie brute du modèle, puis la même
sortie après les contrôles de l'application (valeurs invalides, valeurs inventées) — c'est la
seconde que vit l'utilisateur. Le plan est noté à part, sur les seules demandes que le routeur
a laissées passer avec la bonne intention : premier plan du modèle, puis plan retenu après les
règles du code et une replanification éventuelle.

Usage : `python eval/run_eval.py [jeu.jsonl] [--model NOM] [--json sortie.json] [--limit N]`
Backend selon `LLM_BACKEND` ; modèle : `--model`, sinon `EVAL_MODEL`, sinon `LLM_MODEL`.
La base est une base SQLite temporaire avec les contacts de démonstration.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.tools  # noqa: E402,F401
from app.agents.grounding import clean_task_filters, plan_grounding_error  # noqa: E402
from app.agents.planner import plan_attempts  # noqa: E402
from app.agents.router import check_intent, detect_intent, needs_clarification  # noqa: E402
from app.config import force_simulated, get_settings  # noqa: E402
from app.db.session import init_db, session_scope  # noqa: E402
from app.llm import LLMOutputError, LLMUnavailableError  # noqa: E402
from app.schemas import Entities, Intent  # noqa: E402

DATASET = Path(__file__).parent / "dataset.jsonl"
FREE_TEXT_FIELDS = {"title", "description"}
CODE_FIELDS = frozenset({"date_text"})  # champ de travail du code, absent des annotations
ENV_VARIABLES = ("LLM_BACKEND", "LLM_MODEL", "EVAL_MODEL", "OLLAMA_URL", "LLM_TIMEOUT_S",
                 "LLM_NUM_CTX", "LLM_KEEP_ALIVE")
LLM_ERRORS = (LLMOutputError, LLMUnavailableError)


@dataclass
class Scores:
    """Compteurs du routeur, pour une série (sortie brute ou sortie validée)."""

    total: int = 0
    intent_ok: int = 0
    tp: int = 0
    fp: int = 0
    fn: int = 0
    incomplete: int = 0
    incomplete_detected: int = 0
    complete: int = 0
    wrong_clarifications: int = 0
    invalid_outputs: int = 0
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
    def missing_detection(self) -> float:
        """Part des messages incomplets envoyés en clarification."""
        return self.incomplete_detected / self.incomplete if self.incomplete else 0.0


@dataclass
class PlanScores:
    """Compteurs du planificateur, séparés de ceux du routeur."""

    expected: int = 0        # messages complets annotés avec un plan attendu
    attempted: int = 0       # demandes transmises au planificateur avec la bonne intention
    first_ok: int = 0        # premier plan du modèle conforme au plan attendu
    final_ok: int = 0        # plan retenu après les règles du code conforme au plan attendu
    replanned: int = 0       # premier plan refusé par le code
    dropped: int = 0         # plans retenus dont le code a retiré au moins une étape non permise
    rejected: int = 0        # plan encore refusé après la replanification : la demande échoue
    invalid_outputs: int = 0

    @property
    def plan_accuracy(self) -> float:
        """Exactitude du plan retenu, sur les demandes transmises au planificateur."""
        return self.final_ok / self.attempted if self.attempted else 0.0


@dataclass
class Evaluation:
    """Résultat complet d'un passage."""

    raw: Scores = field(default_factory=Scores)
    validated: Scores = field(default_factory=Scores)
    plan: PlanScores = field(default_factory=PlanScores)
    resolved_recipients: int = 0
    rows: list[dict] = field(default_factory=list)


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


def score_entities(scores: Scores, gold: dict, predicted: Entities,
                   computed: frozenset[str] = CODE_FIELDS) -> None:
    """Met à jour vrais positifs, faux positifs et faux négatifs.

    Un champ de `computed` est rempli par le code et absent des annotations : il n'est pas
    compté en trop.
    """
    predicted_values = predicted.model_dump(mode="json")
    for name in Entities.model_fields:
        expected, got = gold.get(name), predicted_values.get(name)
        if name in computed and not expected:
            continue
        if expected and got and values_match(name, expected, got):
            scores.tp += 1
            continue
        scores.fn += 1 if expected else 0
        scores.fp += 1 if got else 0


def score_example(scores: Scores, example: dict, predicted: Intent | None,
                  computed: frozenset[str] = CODE_FIELDS) -> None:
    """Compare une sortie du routeur à son annotation."""
    scores.total += 1
    incomplete = bool(example["missing_fields"])
    complete = not incomplete and example["intent"] != "autre"
    clarified = needs_clarification(predicted)
    scores.incomplete += 1 if incomplete else 0
    scores.complete += 1 if complete else 0
    scores.incomplete_detected += 1 if incomplete and clarified else 0
    scores.wrong_clarifications += 1 if complete and clarified else 0
    if predicted is None:
        scores.invalid_outputs += 1
        scores.fn += len(example["entities"])
        scores.intent_errors.append(f"[sortie invalide] {example['message']}")
        return
    if predicted.intent.value != example["intent"]:
        scores.intent_errors.append(
            f"[{example['intent']} -> {predicted.intent.value}] {example['message']}")
    scores.intent_ok += 1 if predicted.intent.value == example["intent"] else 0
    score_entities(scores, example["entities"], predicted.entities, computed)


def expected_tools(example: dict, recipient_resolved: bool) -> list[str]:
    """Outils attendus ; la recherche du destinataire n'en fait plus partie si le code l'a faite."""
    tools = example["expected_tools"]
    return [tool for tool in tools if tool != "crm.search"] if recipient_resolved else tools


def score_plan(scores: PlanScores, example: dict, intent: Intent | None,
               recipient_resolved: bool = False) -> dict:
    """Planifie comme l'application et compare les outils à ceux attendus."""
    detail: dict = {"first_tools": None, "final_tools": None, "plan_error": None}
    if not example["expected_tools"]:
        return detail
    scores.expected += 1
    wanted = expected_tools(example, recipient_resolved)
    if intent is None or needs_clarification(intent) or intent.intent.value != example["intent"]:
        return detail
    scores.attempted += 1
    try:
        with session_scope() as db:
            attempts = plan_attempts(
                intent, example["message"], [],
                check=lambda plan: plan_grounding_error(plan, example["message"], db),
                clean=lambda plan: clean_task_filters(plan, example["message"], db))
    except LLM_ERRORS as exc:
        scores.invalid_outputs += 1
        return {**detail, "plan_error": f"{type(exc).__name__} : {exc}"[:200]}
    first, last = attempts[0], attempts[-1]
    proposed = [step.tool for step in sorted((*first.plan.steps, *first.dropped),
                                             key=lambda step: step.id)]
    final = [step.tool for step in last.plan.steps]
    dropped = [step.tool for step in last.dropped]
    scores.first_ok += 1 if proposed == wanted else 0
    scores.replanned += 1 if first.error else 0
    scores.dropped += 1 if dropped and last.error is None else 0
    scores.rejected += 1 if last.error else 0
    scores.final_ok += 1 if last.error is None and final == wanted else 0
    return {"first_tools": proposed, "first_error": first.error, "dropped_tools": dropped,
            "final_tools": None if last.error else final, "plan_error": last.error}


def load_dataset(path: Path) -> list[dict]:
    """Lit le jeu annoté, une ligne JSON par message."""
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def route(message: str) -> tuple[Intent | None, Intent | None, str | None]:
    """Sortie brute du routeur, sortie après les contrôles de l'application, erreur éventuelle."""
    try:
        raw = detect_intent(message, [])
    except LLM_ERRORS as exc:
        return None, None, f"{type(exc).__name__} : {exc}"[:200]
    with session_scope() as db:
        return raw, check_intent(raw, message, db), None


def _entities(intent: Intent | None) -> dict | None:
    """Entités non vides d'une sortie, pour le détail par message."""
    return intent.entities.model_dump(mode="json", exclude_none=True) if intent else None


def evaluate_example(result: Evaluation, example: dict, with_plan: bool = True) -> dict:
    """Passe un message dans le routeur puis le planificateur et cumule les mesures."""
    started = time.perf_counter()
    raw, validated, error = route(example["message"])
    resolved = bool(raw and validated and validated.entities.recipient_email
                    and validated.entities.recipient_email != raw.entities.recipient_email)
    score_example(result.raw, example, raw)
    score_example(result.validated, example, validated,
                  CODE_FIELDS | {"recipient_email"} if resolved else CODE_FIELDS)
    result.resolved_recipients += 1 if resolved else 0
    plan = score_plan(result.plan, example, validated, resolved) if with_plan else {}
    row = {"message": example["message"], "gold_intent": example["intent"],
           "gold_entities": example["entities"], "gold_missing": example["missing_fields"],
           "gold_tools": example["expected_tools"],
           "intent": raw.intent.value if raw else None,
           "raw_entities": _entities(raw), "raw_missing": raw.missing_fields if raw else None,
           "raw_clarified": needs_clarification(raw),
           "entities": _entities(validated),
           "missing": validated.missing_fields if validated else None,
           "clarified": needs_clarification(validated), "recipient_resolved": resolved,
           "error": error, **plan, "duration_s": round(time.perf_counter() - started, 1)}
    result.rows.append(row)
    return row


def evaluate(examples: list[dict], with_plan: bool = True, verbose: bool = False) -> Evaluation:
    """Évalue tous les messages sur une base munie des contacts de démonstration."""
    init_db()
    result = Evaluation()
    for number, example in enumerate(examples, 1):
        row = evaluate_example(result, example, with_plan)
        if verbose:
            print(f"[{number}/{len(examples)}] {row['gold_intent']} -> {row['intent']} | manque brut "
                  f"{row['raw_missing']} / validé {row['missing']} | plan {row.get('final_tools')} "
                  f"| {row['duration_s']} s {row['error'] or row.get('plan_error') or ''}", flush=True)
    return result


def _pair(raw: object, validated: object) -> str:
    """Deux valeurs côte à côte : sortie brute, puis sortie validée."""
    return f"{raw!s:<22}{validated!s}"


def report(result: Evaluation) -> str:
    """Met en forme les résultats : routeur (brut / validé), puis plan."""
    raw, val, plan = result.raw, result.validated, result.plan
    settings = get_settings()
    lines = [
        f"Backend LLM : {settings.llm_backend} | modèle : {settings.llm_model or '—'} "
        f"| messages évalués : {raw.total}",
        "",
        f"ROUTEUR                          {_pair('sortie brute', 'après validation')}",
        f"Exactitude intention (cible 90 %) {_pair(f'{raw.intent_ok}/{raw.total}', f'{val.intent_ok}/{val.total}')}",
        f"F1 des entités (cible 80 %)       {_pair(f'{raw.entity_f1:.1%}', f'{val.entity_f1:.1%}')}",
        f"  justes / en trop / manquées     {_pair(f'{raw.tp} / {raw.fp} / {raw.fn}', f'{val.tp} / {val.fp} / {val.fn}')}",
        f"Détection des manques (85 %)      {_pair(f'{raw.incomplete_detected}/{raw.incomplete}', f'{val.incomplete_detected}/{val.incomplete}')}",
        f"Clarifications à tort             {_pair(f'{raw.wrong_clarifications}/{raw.complete}', f'{val.wrong_clarifications}/{val.complete}')}",
        f"Sorties invalides                 {_pair(raw.invalid_outputs, val.invalid_outputs)}",
        f"Destinataires retrouvés par le code dans les contacts (demande sans adresse) : "
        f"{result.resolved_recipients}",
        "",
        "PLAN (noté à part, sur les demandes transmises au planificateur avec la bonne intention)",
        f"Demandes transmises               {plan.attempted} sur {plan.expected} messages complets",
        f"Premier plan du modèle correct    {plan.first_ok}/{plan.attempted}",
        f"Plan retenu correct               {plan.final_ok}/{plan.attempted} "
        f"({plan.plan_accuracy:.1%}, cible 80 %)",
        f"Plans retenus après retrait d'une étape non permise : {plan.dropped}",
        f"Premiers plans refusés par le code : {plan.replanned} ; demandes en échec après "
        f"replanification : {plan.rejected} ; sorties invalides : {plan.invalid_outputs}",
        f"Exactitude du plan de bout en bout : {plan.final_ok}/{plan.expected}",
        "",
        "ATTENTION : annotations du jeu À VALIDER PAR L'HUMAIN (voir eval/README.md).",
    ]
    if val.intent_errors:
        lines.append("Erreurs d'intention :")
        lines.extend(f"  - {error}" for error in val.intent_errors)
    return "\n".join(lines)


def summary(result: Evaluation) -> dict:
    """Mesures agrégées, pour l'export JSON."""
    durations = [row["duration_s"] for row in result.rows]
    return {"raw": asdict(result.raw) | {"entity_f1": round(result.raw.entity_f1, 3)},
            "validated": asdict(result.validated) | {"entity_f1": round(result.validated.entity_f1, 3)},
            "plan": asdict(result.plan), "resolved_recipients": result.resolved_recipients,
            "median_s": statistics.median(durations) if durations else 0.0,
            "max_s": max(durations, default=0.0), "total_s": round(sum(durations), 1)}


def load_env_file(env_file: Path) -> None:
    """Reprend du fichier `.env` les variables LLM absentes de l'environnement."""
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() in ENV_VARIABLES:
            os.environ.setdefault(name.strip(), value.strip())


def configure(model: str | None) -> None:
    """Choisit le modèle et dirige l'application vers une base temporaire."""
    load_env_file(ROOT / ".env")
    chosen = model or os.environ.get("EVAL_MODEL")
    if chosen:
        os.environ["LLM_MODEL"] = chosen
    folder = tempfile.mkdtemp(prefix="eval_")
    os.environ["DATABASE_URL"] = f"sqlite:///{Path(folder, 'eval.db').as_posix()}"
    force_simulated()


def main() -> None:
    """Point d'entrée en ligne de commande."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", nargs="?", type=Path, default=DATASET)
    parser.add_argument("--model", help="modèle à évaluer (défaut : EVAL_MODEL, puis LLM_MODEL)")
    parser.add_argument("--json", type=Path, help="écrit le détail par message dans ce fichier")
    parser.add_argument("--limit", type=int, help="ne garder que les N premiers messages")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    configure(args.model)
    result = evaluate(load_dataset(args.dataset)[:args.limit], verbose=True)
    print("\n" + report(result))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"model": get_settings().llm_model, "dataset": args.dataset.name,
                   "summary": summary(result), "rows": result.rows}
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
