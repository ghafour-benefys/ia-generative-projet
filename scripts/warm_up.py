"""Échauffement : charge le modèle et lui fait lire une fois le prompt de chaque agent.

Usage : `python scripts/warm_up.py [--model NOM]`

À lancer une minute avant une démonstration. Modèle : `--model`, sinon `DEMO_MODEL`, sinon
`LLM_MODEL` (lus dans l'environnement ou dans `.env`). Le modèle reste ensuite en mémoire
pendant `LLM_KEEP_ALIVE` (30 minutes par défaut).

Charger le modèle ne suffit pas : la première lecture d'un prompt long est lente, les suivantes
sont reprises du cache d'Ollama (mesure dans docs/COMPARAISON_MODELES.md, section 6). Le script
envoie donc le prompt système de chaque agent avec une demande jetable.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ENV_VARIABLES = ("LLM_BACKEND", "LLM_MODEL", "DEMO_MODEL", "OLLAMA_URL", "LLM_TIMEOUT_S",
                 "LLM_NUM_CTX", "LLM_KEEP_ALIVE")
SCHEMA = {"title": "Echauffement", "type": "object",
          "properties": {"ok": {"type": "string"}}, "required": ["ok"]}


def load_env_file(env_file: Path) -> None:
    """Reprend du fichier `.env` les variables LLM absentes de l'environnement."""
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() in ENV_VARIABLES:
            os.environ.setdefault(name.strip(), value.strip())


def agent_prompts() -> dict[str, str]:
    """Prompt système de chaque agent, rendu comme le fait l'application."""
    from app.agents.planner import catalogue
    from app.agents.workers import describe_tools, email_agent, report_agent
    from app.prompts import load_prompt

    return {
        "router": load_prompt("router"),
        "clarifier": load_prompt("clarifier"),
        "planner": load_prompt("planner", catalogue=catalogue()),
        "email_agent": load_prompt("email_agent", outils=describe_tools(email_agent.ALLOWED_TOOLS)),
        "report_agent": load_prompt("report_agent",
                                    outils=describe_tools(report_agent.ALLOWED_TOOLS)),
        "summarizer": load_prompt("summarizer"),
    }


def read_prompts(llm: object) -> None:
    """Fait lire chaque prompt au modèle et affiche la durée de cette première lecture."""
    for name, system in agent_prompts().items():
        started = time.perf_counter()
        llm.chat([{"role": "system", "content": system},
                  {"role": "user", "content": "<demande>ok</demande>"}], SCHEMA)
        print(f"  prompt « {name} » lu en {time.perf_counter() - started:.1f} s", flush=True)


def main() -> int:
    """Charge le modèle, lui fait lire les prompts et affiche les durées."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", help="modèle à charger (défaut : DEMO_MODEL, puis LLM_MODEL)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    load_env_file(ROOT / ".env")
    model = args.model or os.environ.get("DEMO_MODEL") or os.environ.get("LLM_MODEL", "")
    os.environ["LLM_MODEL"] = model
    os.environ["LLM_TIMEOUT_S"] = "600"

    from app.config import get_settings
    from app.llm import LLMUnavailableError, get_llm

    if get_settings().llm_backend == "fake":
        print("LLM simulé (LLM_BACKEND=fake) : rien à charger.")
        return 0
    started = time.perf_counter()
    llm = get_llm()
    try:
        llm.chat([{"role": "user", "content": "Réponds : ok"}], SCHEMA)
        print(f"Modèle « {model} » chargé en {time.perf_counter() - started:.1f} s.", flush=True)
        read_prompts(llm)
    except LLMUnavailableError as exc:
        print(f"ÉCHEC : modèle « {model} » indisponible ({exc}). Vérifier qu'Ollama est lancé.")
        return 1
    print(f"Modèle « {model} » prêt en {time.perf_counter() - started:.1f} s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
