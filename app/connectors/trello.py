"""Tâches dans un tableau Trello.

Une tâche est une carte ouverte ; son numéro est le numéro court de la carte (`idShort`), unique dans
le tableau. Le statut est la liste où se trouve la carte, le responsable un membre du tableau.
"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timezone

from app.connectors.http import HttpConnector
from app.db.models import Task
from app.errors import ToolExecutionError

API = "https://api.trello.com"
CARD_FIELDS = "idShort,name,desc,due,idList,idMembers"
DEFAULT_STATUS = "a_faire"
STATUS_ALIASES = {"terminee": "termine"}


def _fold(text: str) -> str:
    """Minuscules sans accents."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").strip()


def _due(value: date) -> str:
    """Échéance à midi UTC : le jour reste le même en Europe et en Afrique."""
    return f"{value.isoformat()}T12:00:00.000Z"


def _local_day(value: str | None) -> date | None:
    """Jour local d'une échéance Trello."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().date() if value else None


def _created_at(card_id: str) -> datetime:
    """Date de création, inscrite dans les huit premiers caractères de l'identifiant d'une carte."""
    return datetime.fromtimestamp(int(card_id[:8], 16), timezone.utc).replace(tzinfo=None)


class TrelloTasks:
    """Lecture et modification des cartes d'un tableau."""

    def __init__(self, http: HttpConnector, board_id: str, lists: dict[str, str]) -> None:
        self._http, self._board, self._lists = http, board_id, lists
        self._statuses = {list_id: status for status, list_id in lists.items()}

    def _board_items(self, kind: str, fields: str) -> list[dict]:
        """Éléments du tableau : `cards` (ouvertes), `members` ou `lists`."""
        return self._http.call("GET", f"/1/boards/{self._board}/{kind}", params={"fields": fields}) or []

    def check(self) -> None:
        """Vérifie l'accès au tableau et la présence des trois listes, en lecture seule."""
        found = {item["id"] for item in self._board_items("lists", "name")}
        if not set(self._lists.values()) <= found:
            raise ToolExecutionError("Trello : une liste configurée est absente du tableau")

    def _members(self) -> dict[str, dict]:
        """Membres du tableau, par identifiant."""
        return {member["id"]: member for member in self._board_items("members", "fullName,username")}

    def _member_id(self, name: str, members: dict[str, dict]) -> str:
        """Seul membre désigné par ce nom ; aucun ou plusieurs : échec, avant toute écriture."""
        wanted = _fold(name)
        exact = [key for key, m in members.items() if wanted in (_fold(m["fullName"]), _fold(m["username"]))]
        found = exact or [key for key, m in members.items() if wanted in _fold(m["fullName"]).split()]
        if len(found) != 1:
            reason = "plusieurs membres" if found else "aucun membre"
            raise ToolExecutionError(f"Trello : {reason} du tableau pour le responsable « {name} »")
        return found[0]

    def _list_id(self, status: str) -> str:
        """Liste Trello d'un statut de l'application."""
        name = _fold(status).replace(" ", "_")
        name = STATUS_ALIASES.get(name, name)
        if name not in self._lists:
            raise ToolExecutionError(f"Trello : statut inconnu « {status} » (attendu : {', '.join(self._lists)})")
        return self._lists[name]

    def _task(self, card: dict, members: dict[str, dict], names: dict[str, str]) -> Task:
        """Carte sous la forme d'une tâche de l'application, hors de toute session."""
        people = [members[key]["fullName"] for key in card.get("idMembers", []) if key in members]
        list_id = card["idList"]
        return Task(id=card["idShort"], title=card["name"], description=card.get("desc") or None,
                    assignee=", ".join(people) or None, due_date=_local_day(card.get("due")),
                    status=self._statuses.get(list_id) or names.get(list_id, "inconnu"),
                    created_at=_created_at(card["id"]))

    def _list_names(self, cards: list[dict]) -> dict[str, str]:
        """Noms des listes, lus seulement si une carte est hors des trois listes configurées."""
        if all(card["idList"] in self._statuses for card in cards):
            return {}
        return {item["id"]: item["name"] for item in self._board_items("lists", "name")}

    def all(self) -> list[Task]:
        """Toutes les cartes ouvertes, par numéro."""
        cards = sorted(self._board_items("cards", CARD_FIELDS), key=lambda card: card["idShort"])
        members = self._members() if any(card.get("idMembers") for card in cards) else {}
        names = self._list_names(cards)
        return [self._task(card, members, names) for card in cards]

    def get(self, task_id: int) -> Task | None:
        """Une carte ouverte par son numéro."""
        return next((task for task in self.all() if task.id == task_id), None)

    def _card(self, task_id: int) -> dict:
        """Carte brute, ou échec si elle n'est pas dans le tableau."""
        for card in self._board_items("cards", CARD_FIELDS):
            if card["idShort"] == task_id:
                return card
        raise ToolExecutionError(f"Tâche {task_id} introuvable")

    def create(self, title: str, assignee: str | None, due_date: date | None,
               description: str | None) -> Task:
        """Crée une carte dans la liste « à faire »."""
        members = self._members() if assignee else {}
        data = {"idList": self._lists[DEFAULT_STATUS], "name": title}
        if assignee:
            data["idMembers"] = self._member_id(assignee, members)
        if due_date:
            data["due"] = _due(due_date)
        if description:
            data["desc"] = description
        return self._task(self._http.call("POST", "/1/cards", data=data, writes=True), members, {})

    def update(self, task_id: int, fields: dict[str, str]) -> tuple[Task, Task]:
        """Modifie une carte en un seul appel ; renvoie la tâche avant et après."""
        card, members = self._card(task_id), self._members()
        names = self._list_names([card])
        before, data = self._task(card, members, names), {}
        for name, value in fields.items():
            if name == "status":
                data["idList"] = self._list_id(value)
            elif name == "assignee":
                data["idMembers"] = self._member_id(value, members)
            elif name == "due_date":
                data["due"] = _due(date.fromisoformat(value))
            else:
                data[{"title": "name", "description": "desc"}[name]] = value
        changed = self._http.call("PUT", f"/1/cards/{card['id']}", data=data, writes=True)
        return before, self._task(changed, members, names)

    def delete(self, task_id: int) -> Task:
        """Supprime définitivement une carte ; renvoie la tâche supprimée."""
        card = self._card(task_id)
        task = self._task(card, self._members(), self._list_names([card]))
        self._http.call("DELETE", f"/1/cards/{card['id']}", writes=True)
        return task
