"""Affiche les tableaux Trello du compte et leurs listes, pour remplir `.env` ; lecture seule.

Il faut seulement `TRELLO_KEY` et `TRELLO_TOKEN`. Les identifiants affichés ne sont pas des secrets.
Usage : `docker compose exec api python scripts/trello_ids.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.connectors.http import HttpConnector  # noqa: E402
from app.connectors.registry import trello_http  # noqa: E402
from app.errors import ToolError  # noqa: E402


def describe(http: HttpConnector) -> list[str]:
    """Une ligne par tableau ouvert, liste et membre."""
    lines = []
    for board in http.call("GET", "/1/members/me/boards", params={"filter": "open", "fields": "name"}):
        lines.append(f"Tableau « {board['name']} » : TRELLO_BOARD_ID={board['id']}")
        for item in http.call("GET", f"/1/boards/{board['id']}/lists", params={"fields": "name"}):
            lines.append(f"  liste « {item['name']} » : {item['id']}")
        for member in http.call("GET", f"/1/boards/{board['id']}/members", params={"fields": "fullName"}):
            lines.append(f"  membre (responsable possible) : {member['fullName']}")
    return lines or ["Aucun tableau ouvert sur ce compte."]


def main() -> int:
    """Point d'entrée ; code 1 si la clé manque ou si Trello refuse."""
    settings = get_settings()
    if not (settings.trello_key and settings.trello_token):
        print("TRELLO_KEY et TRELLO_TOKEN sont à renseigner dans .env")
        return 1
    try:
        print("\n".join(describe(trello_http(settings))))
    except ToolError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
