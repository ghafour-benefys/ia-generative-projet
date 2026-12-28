"""Trace des appels au modèle : rejoue un message d'un jeu annoté et relève jetons et durées.

Usage : `python scripts/trace_calls.py eval/dev_60.jsonl 36 --model qwen2.5:3b --repeat 5 [--json f]`

Pour chaque appel (routeur puis planificateur, relances comprises) : agent, jetons lus, jetons
générés, durée de lecture du prompt, durée de génération, raison de l'arrêt et sortie produite.
Sert à expliquer un appel lent. La réponse est lue au fil de l'eau : un appel plus long que le
délai de l'application (`LLM_TIMEOUT_S`) n'est pas coupé, il est signalé, pour voir jusqu'où le
modèle serait allé. La base est une base SQLite temporaire.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ENV_VARIABLES = ("LLM_BACKEND", "LLM_MODEL", "DEMO_MODEL", "OLLAMA_URL", "LLM_TIMEOUT_S",
                 "LLM_NUM_CTX", "LLM_KEEP_ALIVE")
AGENTS = {"Intent": "router", "Plan": "planner", "ClarificationQuestion": "clarifier",
          "FinalAnswer": "summarizer", "EmailContent": "email_agent",
          "ReportCommentary": "report_agent"}
OUTPUT_SHOWN = 2000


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
    if model:
        os.environ["LLM_MODEL"] = model
    folder = tempfile.mkdtemp(prefix="trace_")
    os.environ["DATABASE_URL"] = f"sqlite:///{Path(folder, 'trace.db').as_posix()}"
    from app.config import force_simulated

    force_simulated()


class Tracer:
    """Client Ollama qui applique les réglages de l'application et note chaque appel."""

    def __init__(self) -> None:
        import ollama

        from app.config import get_settings

        self._settings = get_settings()
        self._client = ollama.Client(host=self._settings.ollama_url)
        self.calls: list[dict] = []

    def _options(self, title: str) -> dict:
        """Options de génération : celles du client de l'application."""
        from app.llm import DEFAULT_MAX_OUTPUT_TOKENS, MAX_OUTPUT_TOKENS

        return {"temperature": 0, "num_ctx": self._settings.llm_num_ctx,
                "num_predict": MAX_OUTPUT_TOKENS.get(title, DEFAULT_MAX_OUTPUT_TOKENS)}

    def chat(self, messages: list[dict], schema: dict) -> str:
        """Appelle le modèle en lisant la réponse au fil de l'eau, et consigne les mesures."""
        title = schema.get("title", "")
        options = self._options(title)
        call = {"agent": AGENTS.get(title, title), "max_output_tokens": options["num_predict"]}
        started, text, last = time.perf_counter(), "", None
        for last in self._client.chat(model=self._settings.llm_model, messages=messages,
                                      format=schema, options=options, stream=True,
                                      keep_alive=self._settings.llm_keep_alive):
            if not text:
                call["first_token_s"] = round(time.perf_counter() - started, 1)
            text += last.message.content or ""
        call.update(_measures(last, time.perf_counter() - started, self._settings.llm_timeout_s))
        call["output_chars"], call["output"] = len(text), text[:OUTPUT_SHOWN]
        self.calls.append(call)
        return text

    def is_available(self) -> bool:
        """Le traceur ne sert qu'avec un service Ollama joignable."""
        return True


def _seconds(nanoseconds: int | None) -> float | None:
    """Durée d'Ollama (nanosecondes) en secondes."""
    return None if nanoseconds is None else round(nanoseconds / 1e9, 1)


def _measures(last: object, wall_s: float, timeout_s: float) -> dict:
    """Mesures renvoyées par Ollama avec le dernier morceau de la réponse."""
    return {"prompt_tokens": getattr(last, "prompt_eval_count", None),
            "output_tokens": getattr(last, "eval_count", None),
            "load_s": _seconds(getattr(last, "load_duration", None)),
            "prompt_s": _seconds(getattr(last, "prompt_eval_duration", None)),
            "generation_s": _seconds(getattr(last, "eval_duration", None)),
            "done_reason": getattr(last, "done_reason", None),
            "wall_s": round(wall_s, 1), "over_app_timeout": wall_s > timeout_s}


def replay(message: str) -> dict:
    """Routeur, contrôles du code puis planificateur, comme l'évaluation ; renvoie l'issue."""
    from app.agents.grounding import clean_task_filters, plan_grounding_error
    from app.agents.planner import plan_attempts
    from app.agents.router import check_intent, detect_intent, needs_clarification
    from app.db.session import session_scope
    from app.llm import LLMOutputError, LLMUnavailableError

    try:
        raw = detect_intent(message, [])
        with session_scope() as db:
            intent = check_intent(raw, message, db)
        if needs_clarification(intent) or intent.intent.value == "autre":
            return {"intent": intent.intent.value, "missing": intent.missing_fields, "tools": None}
        with session_scope() as db:
            attempts = plan_attempts(
                intent, message, [], check=lambda plan: plan_grounding_error(plan, message, db),
                clean=lambda plan: clean_task_filters(plan, message, db))
    except (LLMOutputError, LLMUnavailableError) as exc:
        return {"error": f"{type(exc).__name__} : {exc}"[:300]}
    last = attempts[-1]
    return {"intent": intent.intent.value, "missing": [], "plan_error": last.error,
            "tools": [step.tool for step in last.plan.steps], "attempts": len(attempts)}


def print_call(call: dict) -> None:
    """Une ligne par appel au modèle."""
    late = "  > DÉLAI DE L'APPLICATION DÉPASSÉ" if call["over_app_timeout"] else ""
    print(f"    {call['agent']:<8} lus {call['prompt_tokens']!s:>5} jetons en {call['prompt_s']!s:>6} s"
          f" | générés {call['output_tokens']!s:>4} / {call['max_output_tokens']} en "
          f"{call['generation_s']!s:>6} s | arrêt : {call['done_reason']} | total "
          f"{call['wall_s']} s{late}", flush=True)


def main() -> int:
    """Point d'entrée en ligne de commande."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset", type=Path)
    parser.add_argument("number", type=int, help="numéro du message dans le jeu (à partir de 1)")
    parser.add_argument("--model", help="modèle (défaut : LLM_MODEL)")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--json", type=Path, help="écrit le détail dans ce fichier")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    configure(args.model)
    from app import llm
    from app.config import get_settings
    from app.db.session import init_db

    lines = [line for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    message = json.loads(lines[args.number - 1])["message"]
    init_db()
    tracer, runs = Tracer(), []
    llm.set_llm(tracer)
    print(f"Modèle : {get_settings().llm_model} | message {args.number} : {message}")
    for number in range(1, args.repeat + 1):
        before, started = len(tracer.calls), time.perf_counter()
        outcome = replay(message)
        calls = tracer.calls[before:]
        print(f"  passage {number} : {round(time.perf_counter() - started, 1)} s | {outcome}")
        for call in calls:
            print_call(call)
        runs.append({"run": number, "outcome": outcome, "calls": calls})
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"model": get_settings().llm_model, "dataset": args.dataset.name,
                   "number": args.number, "message": message, "runs": runs}
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
