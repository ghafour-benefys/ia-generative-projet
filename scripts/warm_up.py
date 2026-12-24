"""Échauffement : charge le modèle et lui fait lire une fois le prompt de chaque agent.

Usage : `python scripts/warm_up.py [--model NOM]`

À lancer une minute avant une démonstration. Modèle : `--model`, sinon `DEMO_MODEL`, sinon
`LLM_MODEL` (lus dans l'environnement ou dans `.env`). Le modèle reste ensuite en mémoire
pendant `LLM_KEEP_ALIVE` (30 minutes par défaut).

Charger le modèle ne suffit pas : la première lecture d'un prompt long est lente, les suivantes
sont reprises du cache d'Ollama (mesure dans docs/COMPARAISON_MODELES.md, section 6). Le script
envoie donc le prompt système de chaque agent avec une demande jetable (`app/warmup.py`).
L'API fait la même chose seule à son démarrage, avec `LLM_MODEL`.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ENV_VARIABLES = ("LLM_BACKEND", "LLM_MODEL", "DEMO_MODEL", "OLLAMA_URL", "LLM_LOAD_TIMEOUT_S",
                 "LLM_NUM_CTX", "LLM_KEEP_ALIVE")


def load_env_file(env_file: Path) -> None:
    """Reprend du fichier `.env` les variables LLM absentes de l'environnement."""
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() in ENV_VARIABLES:
            os.environ.setdefault(name.strip(), value.strip())


def main() -> int:
    """Charge le modèle, lui fait lire les prompts et affiche les durées."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", help="modèle à charger (défaut : DEMO_MODEL, puis LLM_MODEL)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    load_env_file(ROOT / ".env")
    model = args.model or os.environ.get("DEMO_MODEL") or os.environ.get("LLM_MODEL", "")
    os.environ["LLM_MODEL"] = model

    from app.config import get_settings
    from app.llm import LLMUnavailableError
    from app.warmup import warm_up

    if get_settings().llm_backend == "fake":
        print("LLM simulé (LLM_BACKEND=fake) : rien à charger.")
        return 0
    try:
        warm_up(lambda line: print(line, flush=True))
    except LLMUnavailableError as exc:
        print(f"ÉCHEC : modèle « {model} » indisponible ({exc}). Vérifier qu'Ollama est lancé.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
