"""Passe le routeur sur un jeu annoté et liste les clarifications demandées à tort.

Usage : `python scripts/diagnose_router.py [eval/dev_60.jsonl] [--json sortie.json] [--limit N]`

Sert à la mise au point : à lancer sur `eval/dev_60.jsonl` uniquement, jamais sur le jeu de test.
Backend et modèle : variables d'environnement, ou à défaut le fichier `.env`.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "eval"))

import run_eval as ev  # noqa: E402
import smoke_test  # noqa: E402,F401 - charge `.env` et dirige vers une base temporaire

from app.agents.router import detect_intent, needs_clarification  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.llm import get_llm, set_llm  # noqa: E402


class Recorder:
    """Client LLM qui garde la dernière sortie brute du vrai client."""

    def __init__(self) -> None:
        self._inner = get_llm()
        self.raw = ""

    def chat(self, messages: list[dict], schema: dict) -> str:
        """Relaie l'appel et mémorise le texte brut renvoyé."""
        self.raw = self._inner.chat(messages, schema)
        return self.raw

    def is_available(self) -> bool:
        """Relaie la disponibilité du vrai client."""
        return self._inner.is_available()


def run_example(recorder: Recorder, example: dict) -> dict:
    """Routeur sur un message ; renvoie prédiction, sortie brute et durée."""
    started = time.perf_counter()
    try:
        predicted, error = detect_intent(example["message"], []), None
    except Exception as exc:  # noqa: BLE001 - sortie invalide ou délai : consigné, pas fatal
        predicted, error = None, f"{type(exc).__name__} : {exc}"[:200]
    clarified = needs_clarification(predicted)
    complete = not example["missing_fields"] and example["intent"] != "autre"
    return {"message": example["message"], "gold_intent": example["intent"],
            "gold_entities": example["entities"], "gold_missing": example["missing_fields"],
            "intent": predicted.intent.value if predicted else None,
            "missing": predicted.missing_fields if predicted else None,
            "confidence": predicted.confidence if predicted else None,
            "clarified": clarified, "complete": complete,
            "wrong_clarification": complete and clarified,
            "missed_clarification": bool(example["missing_fields"]) and not clarified,
            "raw": recorder.raw, "error": error,
            "duration_s": round(time.perf_counter() - started, 1), "predicted": predicted}


def summarize(rows: list[dict], scores: ev.Scores) -> dict:
    """Mesures agrégées du passage."""
    complete = [row for row in rows if row["complete"]]
    incomplete = [row for row in rows if row["gold_missing"]]
    durations = [row["duration_s"] for row in rows]
    return {"messages": len(rows), "intent_ok": scores.intent_ok,
            "entity_f1": round(scores.entity_f1, 3), "tp": scores.tp, "fp": scores.fp, "fn": scores.fn,
            "complete": len(complete),
            "wrong_clarifications": sum(1 for row in complete if row["wrong_clarification"]),
            "incomplete": len(incomplete),
            "incomplete_clarified": sum(1 for row in incomplete if row["clarified"]),
            "invalid_outputs": scores.invalid_outputs,
            "median_s": statistics.median(durations) if durations else 0.0,
            "max_s": max(durations, default=0.0), "total_s": round(sum(durations), 1)}


def main() -> int:
    """Point d'entrée : passe le jeu, affiche les erreurs de clarification et le bilan."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", nargs="?", type=Path, default=ROOT / "eval" / "dev_60.jsonl")
    parser.add_argument("--json", type=Path, help="écrit le détail dans ce fichier JSON")
    parser.add_argument("--limit", type=int, help="ne garder que les N premiers messages")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    settings = get_settings()
    print(f"Backend : {settings.llm_backend} | modèle : {settings.llm_model} | jeu : {args.dataset.name}",
          flush=True)
    recorder = Recorder()
    set_llm(recorder)
    scores, rows = ev.Scores(), []
    for number, example in enumerate(ev.load_dataset(args.dataset)[:args.limit], 1):
        row = run_example(recorder, example)
        ev.score_example(scores, example, row.pop("predicted"))
        rows.append(row)
        flag = "CLARIF. À TORT" if row["wrong_clarification"] else (
            "MANQUE NON VU" if row["missed_clarification"] else "ok")
        print(f"[{number}] {flag} | {row['gold_intent']} -> {row['intent']} | manque {row['missing']} "
              f"| {row['duration_s']} s | {row['message']}", flush=True)
        if flag != "ok" or row["error"]:
            print(f"      sortie brute : {row['raw']}\n      {row['error'] or ''}", flush=True)
    summary = summarize(rows, scores)
    print("\nBILAN : " + json.dumps(summary, ensure_ascii=False))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"model": settings.llm_model, "dataset": args.dataset.name,
                                         "summary": summary, "rows": rows},
                                        ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
