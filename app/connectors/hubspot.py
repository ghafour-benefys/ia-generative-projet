"""Contacts dans HubSpot (API CRM v3), sous la forme des contacts de l'application.

Le statut est lu et écrit dans une propriété au choix (`HUBSPOT_STATUS_PROPERTY`). HubSpot archive un
contact supprimé au lieu de l'effacer.
"""
from __future__ import annotations

import logging

from app.connectors.http import HttpConnector, RecordNotFoundError
from app.db.models import Contact

API = "https://api.hubapi.com"
PATH = "/crm/v3/objects/contacts"
PAGE = 100
MAX_PAGES = 10
_logger = logging.getLogger("agent.connectors")


class HubSpotCrm:
    """Lecture et modification des contacts."""

    def __init__(self, http: HttpConnector, status_property: str) -> None:
        self._http, self._status = http, status_property
        self._properties = ["firstname", "lastname", "email", "company", status_property]

    def _contact(self, record_id: str, values: dict) -> Contact:
        """Enregistrement HubSpot sous la forme d'un contact, hors de toute session."""
        name = " ".join(part for part in (values.get("firstname"), values.get("lastname")) if part)
        return Contact(id=int(record_id), name=name, email=values.get("email") or None,
                       company=values.get("company") or None, status=values.get(self._status) or "")

    def check(self) -> None:
        """Vérifie le jeton en lisant un seul contact."""
        self._http.call("GET", PATH, params={"limit": 1})

    def _search(self, body: dict) -> tuple[int, list[Contact]]:
        """Nombre total de réponses et première page."""
        found = self._http.call("POST", f"{PATH}/search",
                                json={"properties": self._properties, "limit": PAGE, **body})
        return found["total"], [self._contact(row["id"], row["properties"]) for row in found["results"]]

    @staticmethod
    def _equals(name: str, value: str) -> dict:
        """Recherche des contacts dont une propriété vaut exactement cette valeur."""
        return {"filterGroups": [{"filters": [{"propertyName": name, "operator": "EQ", "value": value}]}]}

    def search(self, query: str) -> tuple[int, list[Contact]]:
        """Recherche plein texte ; sans texte, les premiers contacts."""
        return self._search({"query": query} if query else {})

    def has_email(self, address: str) -> bool:
        """Vrai si un contact porte cette adresse."""
        return self._search(self._equals("email", address))[0] > 0

    def count_status(self, status: str) -> int:
        """Nombre de contacts portant ce statut."""
        return self._search(self._equals(self._status, status))[0]

    def all(self) -> list[Contact]:
        """Tous les contacts, ou aucun s'il y en a trop pour affirmer qu'un nom n'en désigne qu'un seul."""
        contacts: list[Contact] = []
        params: dict = {"limit": PAGE, "properties": ",".join(self._properties)}
        for _ in range(MAX_PAGES):
            page = self._http.call("GET", PATH, params=params)
            contacts += [self._contact(row["id"], row["properties"]) for row in page["results"]]
            after = page.get("paging", {}).get("next", {}).get("after")
            if after is None:
                return contacts
            params["after"] = after
        _logger.warning("HubSpot : plus de %s contacts, recherche par nom désactivée", PAGE * MAX_PAGES)
        return []

    def _read(self, record_id: int) -> dict:
        """Propriétés d'un contact."""
        params = {"properties": ",".join(self._properties)}
        return self._http.call("GET", f"{PATH}/{record_id}", params=params)["properties"]

    def get(self, record_id: int) -> Contact | None:
        """Un contact par son numéro."""
        try:
            return self._contact(str(record_id), self._read(record_id))
        except RecordNotFoundError:
            return None

    def _changes(self, fields: dict[str, str]) -> dict[str, str]:
        """Propriétés HubSpot à écrire ; le nom est séparé en prénom et reste."""
        changes = {}
        for name, value in fields.items():
            if name == "name":
                changes["firstname"], _, changes["lastname"] = value.strip().partition(" ")
            else:
                changes[self._status if name == "status" else name] = value
        return changes

    def update(self, record_id: int, fields: dict[str, str]) -> tuple[Contact, Contact]:
        """Modifie un contact en un seul appel ; renvoie le contact avant et après."""
        before, changes = self._read(record_id), self._changes(fields)
        done = self._http.call("PATCH", f"{PATH}/{record_id}", json={"properties": changes}, writes=True)
        after = {**before, **changes, **(done or {}).get("properties", {})}
        return self._contact(str(record_id), before), self._contact(str(record_id), after)

    def delete(self, record_id: int) -> Contact:
        """Archive un contact ; renvoie le contact archivé."""
        contact = self._contact(str(record_id), self._read(record_id))
        self._http.call("DELETE", f"{PATH}/{record_id}", writes=True)
        return contact
