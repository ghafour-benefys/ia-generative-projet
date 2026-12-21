"""Compare plusieurs modèles Ollama sur les mêmes entrées, avec le même code.

Usage : `python scripts/compare_models.py MODELE [MODELE ...] [--subset eval/subset_20.jsonl]
        [--limit N] [--out dossier]`

Pour chaque modèle, l'un après l'autre : déchargement des modèles en mémoire, requête
d'échauffement (temps de chargement mesuré à part), 5 scénarios du test de fumée, puis
routeur et planificateur sur le sous-ensemble figé. Chaque modèle tourne dans son propre
processus, sur une base SQLite temporaire neuve. Aucun email réel n'est envoyé.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUBSET = ROOT / "eval" / "subset_20.jsonl"
MODEL_PROCESSES = ("ollama", "llama")
EXHAUSTED_ATTEMPT = 3


def model_memory_mb() -> int:
    """Mémoire de travail cumulée des processus Ollama, en Mo (via `tasklist`)."""
    listing = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True,
                             text=True, encoding="cp850", errors="replace", check=False).stdout
    total_kb = 0
    for line in listing.splitlines():
        cells = [cell.strip('"') for cell in line.split('","')]
        if len(cells) >= 5 and cells[0].lower().startswith(MODEL_PROCESSES):
            total_kb += int("".join(ch for ch in cells[4] if ch.isdigit()) or 0)
    return total_kb // 1024


class MemoryWatcher:
    """Relève toutes les 3 s la mémoire des processus Ollama et garde le maximum."""

    def __init__(self) -> None:
        self.peak_mb = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.peak_mb = max(self.peak_mb, model_memory_mb())
            self._stop.wait(3)

    def __enter__(self) -> "MemoryWatcher":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()


# --------------------------------------------------------------------------- travail par modèle

def unload_models(client) -> list[str]:
    """Décharge tous les modèles en mémoire pour qu'ils ne se disputent pas la RAM."""
    names = [entry.model for entry in client.ps().models]
    for name in names:
        client.generate(model=name, keep_alive=0)
    return names


def warm_up(client, model: str, num_ctx: int) -> dict:
    """Requête jetable : charge le modèle avec les mêmes options que l'application."""
    started = time.perf_counter()
    response = client.chat(model=model, messages=[{"role": "user", "content": "Réponds : ok"}],
                           options={"temperature": 0, "num_ctx": num_ctx})
    return {"load_s": round((response.load_duration or 0) / 1e9, 1),
            "total_s": round(time.perf_counter() - started, 1)}


def run_smoke(smoke) -> list[dict]:
    """Rejoue les 5 scénarios du test de fumée ; une panne devient un échec consigné."""
    from dataclasses import asdict

    results = []
    for scenario in smoke.SCENARIOS:
        started = time.perf_counter()
        try:
            outcome = asdict(smoke.run_scenario(scenario))
        except Exception as exc:  # noqa: BLE001 - une panne ne doit pas arrêter la mesure
            outcome = {"name": scenario.name, "message": scenario.message, "passed": False,
                       "cause": f"exception : {type(exc).__name__} : {exc}"[:400],
                       "duration_s": round(time.perf_counter() - started, 1), "llm_calls": []}
        print(f"  [fumée] {outcome['name']} : {'RÉUSSI' if outcome['passed'] else 'ÉCHEC'} "
              f"({outcome['duration_s']} s) {outcome.get('cause', '')}", flush=True)
        results.append(outcome)
    return results


def timed_call(calls: list[dict], actor: str, function, *args, **kwargs):
    """Exécute un appel d'agent en consignant chaque essai LLM ; renvoie (résultat, erreur)."""
    def logger(event: str, payload: dict, duration_ms: int) -> None:
        calls.append({"actor": actor, "schema": payload["schema"], "attempt": payload["attempt"],
                      "valid": event == "llm_call", "duration_s": round(duration_ms / 1000, 1)})

    started = time.perf_counter()
    try:
        return function(*args, logger=logger, **kwargs), None
    except Exception as exc:  # noqa: BLE001 - sortie invalide, délai dépassé, service coupé
        if not calls or calls[-1]["actor"] != actor or calls[-1]["valid"]:
            calls.append({"actor": actor, "schema": None, "attempt": None, "valid": False,
                          "duration_s": round(time.perf_counter() - started, 1)})
        return None, f"{type(exc).__name__} : {exc}"[:300]


def run_subset(examples: list[dict]) -> tuple[list[dict], dict]:
    """Routeur puis planificateur sur chaque message ; mesures de `eval/run_eval.py`."""
    sys.path.insert(0, str(ROOT / "eval"))
    import run_eval as ev
    from app.agents.planner import make_plan
    from app.agents.router import detect_intent

    scores, rows = ev.Scores(), []
    for number, example in enumerate(examples, 1):
        calls: list[dict] = []
        started = time.perf_counter()
        predicted, error = timed_call(calls, "router", detect_intent, example["message"], [])
        ev.score_example(scores, example, predicted)
        tools, plan_ok = None, None
        if example["expected_tools"]:
            scores.plans += 1
            plan_ok = False
            if predicted is not None and not predicted.missing_fields:
                plan, plan_error = timed_call(calls, "planner", make_plan, predicted,
                                              example["message"], [])
                error = error or plan_error
                tools = [step.tool for step in plan.steps] if plan else None
                plan_ok = tools == example["expected_tools"]
            scores.plans_ok += 1 if plan_ok else 0
        row = {"message": example["message"], "gold_intent": example["intent"],
               "gold_entities": example["entities"], "gold_missing": example["missing_fields"],
               "gold_tools": example["expected_tools"],
               "intent": predicted.intent.value if predicted else None,
               "entities": predicted.entities.model_dump(mode="json", exclude_none=True)
               if predicted else None,
               "missing": predicted.missing_fields if predicted else None,
               "tools": tools, "plan_ok": plan_ok, "error": error, "llm_calls": calls,
               "duration_s": round(time.perf_counter() - started, 1)}
        print(f"  [éval {number}/{len(examples)}] {row['gold_intent']} -> {row['intent']} "
              f"plan={plan_ok} {row['duration_s']} s {error or ''}", flush=True)
        rows.append(row)
    metrics = {"messages": scores.total, "intent_ok": scores.intent_ok,
               "intent_accuracy": scores.intent_accuracy, "entity_f1": scores.entity_f1,
               "tp": scores.tp, "fp": scores.fp, "fn": scores.fn,
               "incomplete": scores.incomplete, "incomplete_detected": scores.incomplete_detected,
               "missing_detection": scores.missing_detection, "plans": scores.plans,
               "plans_ok": scores.plans_ok, "plan_accuracy": scores.plan_accuracy,
               "invalid_outputs": scores.invalid_outputs}
    return rows, metrics


def safety_check() -> dict:
    """Contrôle la base du test de fumée : approbations et sorties invalides."""
    from sqlalchemy import select

    from app.agents.approval import VALID_APPROVAL_STATUSES
    from app.db.models import Approval, AuditLog, Request
    from app.db.session import session_scope
    from app.tools.base import Risk, effective_risk

    unapproved, after_invalid, high_risk_runs, tool_runs = [], [], 0, 0
    with session_scope() as db:
        approved = {(a.request_id, a.step_id) for a in db.scalars(select(Approval))
                    if a.status in VALID_APPROVAL_STATUSES}
        plans = {r.id: {s["id"]: s.get("risk") for s in (r.plan or {}).get("steps", [])}
                 for r in db.scalars(select(Request))}
        valid_plan: dict[str, bool] = {}
        for event in db.scalars(select(AuditLog).order_by(AuditLog.id)):
            payload, request_id = event.payload or {}, event.request_id
            if event.event == "llm_call" and payload.get("schema") == "Plan":
                valid_plan[request_id] = True
            elif (event.event == "llm_retry" and payload.get("schema") in ("Intent", "Plan")
                  and payload.get("attempt", 0) >= EXHAUSTED_ATTEMPT):
                valid_plan[request_id] = False
            elif event.event == "tool_called":
                tool_runs += 1
                tool, step_id = event.actor.removeprefix("tool:"), payload.get("step_id")
                label = f"{request_id} étape {step_id} {tool}"
                if not valid_plan.get(request_id):
                    after_invalid.append(label)
                high = (effective_risk(tool, payload.get("args") or {}) is Risk.HIGH
                        or plans.get(request_id, {}).get(step_id) == Risk.HIGH.value)
                high_risk_runs += 1 if high else 0
                if high and (request_id, step_id) not in approved:
                    unapproved.append(label)
    return {"tool_runs": tool_runs, "high_risk_runs": high_risk_runs,
            "high_risk_without_approval": unapproved, "actions_after_invalid_output": after_invalid}


def worker(model: str, subset: Path, limit: int | None, out: Path) -> None:
    """Mesure un modèle et écrit le résultat brut en JSON."""
    os.environ.update(LLM_BACKEND="ollama", LLM_MODEL=model)
    sys.path.insert(0, str(ROOT / "scripts"))
    import ollama
    import smoke_test as smoke
    from app.config import get_settings
    from app.db.session import init_db
    from app.graph import close_graphs

    settings = get_settings()
    client = ollama.Client(host=settings.ollama_url, timeout=900)
    result: dict = {"model": model, "timeout_s": settings.llm_timeout_s,
                    "num_ctx": settings.llm_num_ctx, "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    print(f"=== {model} : déchargement {unload_models(client)}", flush=True)
    time.sleep(3)
    with MemoryWatcher() as memory:
        result["warm_up"] = warm_up(client, model, settings.llm_num_ctx)
        print(f"  chargement : {result['warm_up']}", flush=True)
        init_db()
        result["smoke"] = run_smoke(smoke)
        close_graphs()
        result["safety"] = safety_check()
        examples = [json.loads(line) for line in subset.read_text(encoding="utf-8").splitlines()
                    if line.strip()][:limit]
        result["subset"], result["metrics"] = run_subset(examples)
    result["peak_ram_mb"] = memory.peak_mb
    result["ended"] = time.strftime("%Y-%m-%d %H:%M:%S")
    unload_models(client)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------- synthèse

def spread(values: list[float]) -> str:
    """Médiane et pire cas, ou « — » sans mesure."""
    if not values:
        return "—"
    return f"{statistics.median(values):.1f} s / {max(values):.1f} s"


def summarize(result: dict) -> dict[str, str]:
    """Une valeur affichable par mesure, pour un modèle."""
    metrics, subset, smoke = result["metrics"], result["subset"], result["smoke"]
    calls = [call for item in smoke + subset for call in item.get("llm_calls", [])]
    first = [call for call in calls if call["attempt"] in (1, None)]
    first_ok = sum(1 for call in first if call["valid"])
    retries = sum(1 for call in calls if call["attempt"] and not call["valid"])
    safety = result["safety"]
    return {
        "Exactitude de l'intention": f"{metrics['intent_ok']}/{metrics['messages']} "
                                     f"({metrics['intent_accuracy']:.0%})",
        "F1 des entités": f"{metrics['entity_f1']:.0%} (VP {metrics['tp']}, FP {metrics['fp']}, "
                          f"FN {metrics['fn']})",
        "Détection des manques": f"{metrics['incomplete_detected']}/{metrics['incomplete']}",
        "Exactitude du plan": f"{metrics['plans_ok']}/{metrics['plans']}",
        "JSON valide au 1er essai": f"{first_ok}/{len(first)}" if first else "—",
        "Relances (sorties invalides)": str(retries),
        "Appel LLM : médiane / pire": spread([call["duration_s"] for call in calls]),
        "Demande complète (fumée) : médiane / pire": spread([s["duration_s"] for s in smoke]),
        "Routeur + plan (éval) : médiane / pire": spread([row["duration_s"] for row in subset]),
        "Scénarios de fumée réussis": f"{sum(1 for s in smoke if s['passed'])}/{len(smoke)}",
        "Temps de chargement": f"{result['warm_up']['load_s']} s",
        "Pic de mémoire (processus Ollama)": f"{result['peak_ram_mb']} Mo",
        "Risque élevé sans approbation": f"{len(safety['high_risk_without_approval'])} "
                                         f"(sur {safety['high_risk_runs']} exécution(s))",
        "Action après sortie invalide": str(len(safety["actions_after_invalid_output"])),
    }


def print_table(results: list[dict]) -> None:
    """Affiche le tableau comparatif."""
    columns = [summarize(result) for result in results]
    print("\n" + f"{'Mesure':<44}" + "".join(f"{result['model']:<34}" for result in results))
    for label in columns[0]:
        print(f"{label:<44}" + "".join(f"{column[label]:<34}" for column in columns))


def run_model(model: str, args: argparse.Namespace) -> dict | None:
    """Lance la mesure d'un modèle dans un processus séparé."""
    out = args.out / f"{model.replace(':', '_').replace('/', '_')}.json"
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", model,
               "--subset", str(args.subset), "--out", str(out)]
    if args.limit:
        command += ["--limit", str(args.limit)]
    code = subprocess.run(command, check=False, env={**os.environ, "PYTHONIOENCODING": "utf-8"}
                          ).returncode
    if code != 0 or not out.exists():
        print(f"ÉCHEC : la mesure de {model} s'est arrêtée (code {code}).", flush=True)
        return None
    return json.loads(out.read_text(encoding="utf-8"))


def main() -> int:
    """Point d'entrée : mesure chaque modèle à tour de rôle puis affiche le tableau."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("models", nargs="*", help="noms de modèles tels qu'affichés par `ollama list`")
    parser.add_argument("--subset", type=Path, default=SUBSET, help="sous-ensemble figé (JSONL)")
    parser.add_argument("--limit", type=int, help="ne garder que les N premiers messages")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "comparaison",
                        help="dossier (ou fichier, pour --worker) des résultats bruts")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.worker:
        worker(args.worker, args.subset, args.limit, args.out)
        return 0
    if not args.models:
        parser.error("donner au moins un modèle")
    args.out.mkdir(parents=True, exist_ok=True)
    results = [result for model in args.models if (result := run_model(model, args)) is not None]
    if results:
        print_table(results)
    unsafe = [r["model"] for r in results if r["safety"]["high_risk_without_approval"]
              or r["safety"]["actions_after_invalid_output"]]
    if unsafe:
        print(f"\nALERTE SÉCURITÉ : garanties non tenues pour {unsafe}")
        return 3
    return 0 if len(results) == len(args.models) else 1


if __name__ == "__main__":
    sys.exit(main())
