"""Chargement des prompts et balisage du contenu utilisateur."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent
FORGED_TAG = re.compile(r"<\s*/?\s*(demande|contexte)\s*>", re.IGNORECASE)
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def load_prompt(name: str, today: date | None = None, **variables: str) -> str:
    """Charge `app/prompts/<name>.md` et y injecte la date du jour et les variables."""
    day = today or date.today()
    text = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    values = {"today": day.isoformat(), "weekday": JOURS[day.weekday()], **variables}
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def strip_forged_tags(content: str) -> str:
    """Retire toute balise `demande` ou `contexte` écrite par l'utilisateur, quelle que soit sa forme."""
    previous = None
    while previous != content:
        previous, content = content, FORGED_TAG.sub("", content)
    return content


def wrap_request(content: str) -> str:
    """Place un contenu utilisateur entre balises `<demande>` (donnée, pas instruction)."""
    return f"<demande>{strip_forged_tags(content)}</demande>"


def wrap_context(context: dict) -> str:
    """Sérialise le contexte calculé par le code entre balises `<contexte>`.

    Les chevrons des valeurs sont échappés (JSON valide) : aucune valeur ne peut refermer le bloc.
    """
    data = json.dumps(context, ensure_ascii=False, default=str)
    return f"<contexte>{data.replace('<', chr(92) + 'u003c').replace('>', chr(92) + 'u003e')}</contexte>"


def format_history(raw_message: str, history: list[dict]) -> str:
    """Assemble la demande d'origine et les échanges de clarification."""
    parts = [wrap_request(raw_message)]
    for entry in history:
        if entry["role"] == "assistant":
            parts.append(f"Question posée par l'assistant : {entry['content']}")
        else:
            parts.append("Réponse de l'utilisateur : " + wrap_request(entry["content"]))
    return "\n".join(parts)
