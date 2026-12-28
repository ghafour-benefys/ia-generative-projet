"""Faux services HTTP et SMTP : aucun test ne sort de la machine."""
from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx

SECRETS = ("cle-trello-test", "jeton-trello-test", "jeton-hubspot-test", "mdp-smtp-test")
WRITES = ("PUT", "PATCH", "DELETE")

TRELLO_ENV = {"TASKS_CONNECTOR": "trello", "TRELLO_KEY": SECRETS[0], "TRELLO_TOKEN": SECRETS[1],
              "TRELLO_BOARD_ID": "tableau", "TRELLO_LIST_A_FAIRE": "L1", "TRELLO_LIST_EN_COURS": "L2",
              "TRELLO_LIST_TERMINE": "L3"}
HUBSPOT_ENV = {"CRM_CONNECTOR": "hubspot", "HUBSPOT_TOKEN": SECRETS[2]}
SMTP_ENV = {"EMAIL_CONNECTOR": "smtp", "SMTP_HOST": "smtp.test", "SMTP_USER": "agent",
            "SMTP_PASSWORD": SECRETS[3], "SMTP_FROM": "agent@exemple.com"}


class FakeService:
    """Service HTTP simulé ; `failure` : code HTTP ou exception renvoyée sur les appels visés."""

    host = ""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.failure: int | Exception | None = None
        self.fails_on: tuple[str, ...] = ("GET", "POST", *WRITES)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.failure is not None and request.method in self.fails_on:
            if isinstance(self.failure, Exception):
                raise self.failure
            return httpx.Response(self.failure, text=f"refus {' '.join(SECRETS)}")
        return self.answer(request)

    def answer(self, request: httpx.Request) -> httpx.Response:
        raise NotImplementedError

    def count(self, *methods: str) -> int:
        return sum(request.method in methods for request in self.requests)


class FakeTrello(FakeService):
    """Tableau de deux cartes et de trois membres."""

    host = "api.trello.com"

    def __init__(self) -> None:
        super().__init__()
        self.cards = [
            {"id": "6769a000aaaaaaaaaaaaaaaa", "idShort": 7, "name": "Relancer Atlas", "desc": "",
             "due": "2026-12-31T12:00:00.000Z", "idList": "L1", "idMembers": ["m1"]},
            {"id": "6769a001bbbbbbbbbbbbbbbb", "idShort": 3, "name": "Archive", "desc": "vieux",
             "due": None, "idList": "L9", "idMembers": []}]
        self.members = [{"id": "m1", "fullName": "Sara Benali", "username": "sarab"},
                        {"id": "m2", "fullName": "Karim Haddad", "username": "karimh"},
                        {"id": "m3", "fullName": "Karim Alaoui", "username": "karima"}]

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET":
            data = {"cards": self.cards, "members": self.members, "lists": [{"id": "L9", "name": "Idées"}]}
            return httpx.Response(200, json=data[path.rsplit("/", 1)[1]])
        sent = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        if "idMembers" in sent:
            sent["idMembers"] = sent["idMembers"].split(",")
        if request.method == "POST":
            blank = {"id": "6769a002cccccccccccccccc", "idShort": 8, "desc": "", "due": None, "idMembers": []}
            return httpx.Response(200, json={**blank, **sent})
        card = next(card for card in self.cards if path.endswith(card["id"]))
        if request.method == "DELETE":
            self.cards.remove(card)
            return httpx.Response(200, json={"limits": {}})
        card.update(sent)
        return httpx.Response(200, json=card)


class FakeHubSpot(FakeService):
    """CRM d'un contact, numéro 501."""

    host = "api.hubapi.com"

    def __init__(self) -> None:
        super().__init__()
        self.contacts = {"501": {"firstname": "Claire", "lastname": "Dupont", "company": "Atlas",
                                 "email": "claire@atlas.fr", "hs_lead_status": "actif"}}
        self.endless = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        rows = [{"id": key, "properties": dict(values)} for key, values in self.contacts.items()]
        path = request.url.path
        if path.endswith("/search"):
            body = json.loads(request.content)
            for group in body.get("filterGroups", []):
                for rule in group["filters"]:
                    rows = [r for r in rows if r["properties"].get(rule["propertyName"]) == rule["value"]]
            return httpx.Response(200, json={"total": len(rows), "results": rows})
        if path.endswith("/contacts"):
            paging = {"paging": {"next": {"after": "2"}}} if self.endless else {}
            return httpx.Response(200, json={"results": rows, **paging})
        key = path.rsplit("/", 1)[1]
        if key not in self.contacts:
            return httpx.Response(404, json={"message": "absent"})
        if request.method == "DELETE":
            del self.contacts[key]
            return httpx.Response(204)
        if request.method == "PATCH":
            changes = json.loads(request.content)["properties"]
            self.contacts[key].update(changes)
            return httpx.Response(200, json={"id": key, "properties": changes})
        return httpx.Response(200, json={"id": key, "properties": dict(self.contacts[key])})


class FakeSmtp:
    """Serveur SMTP simulé ; chaque étape peut échouer."""

    def __init__(self) -> None:
        self.failures: dict[str, Exception] = {}
        self.steps: list[str] = []
        self.sent: list = []

    def __call__(self, host: str, port: int, timeout: float, **_: object) -> "FakeSmtp":
        self.timeout = timeout
        self._do("connect")
        return self

    def _do(self, step: str) -> None:
        self.steps.append(step)
        if step in self.failures:
            raise self.failures[step]

    def starttls(self, context: object) -> None:
        self._do("starttls")

    def login(self, user: str, password: str) -> None:
        self._do("login")

    def send_message(self, message: object) -> None:
        self._do("send")
        self.sent.append(message)

    def quit(self) -> None:
        self._do("quit")

    def close(self) -> None:
        """Fermeture sans échange."""


def use(monkeypatch, env: dict[str, str], service: FakeService | None = None) -> None:
    """Active un connecteur et le branche sur un faux service."""
    from app.connectors import http

    for name, value in env.items():
        monkeypatch.setenv(name, value)
    if service is not None:
        others = http.TRANSPORT.handler

        def route(request: httpx.Request) -> httpx.Response:
            return service(request) if request.url.host == service.host else others(request)

        monkeypatch.setattr(http, "TRANSPORT", httpx.MockTransport(route))
