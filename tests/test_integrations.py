"""Gmail, Slack et page Intégrations : aucun message ne sort de la machine."""
from __future__ import annotations

import json
import smtplib

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import force_simulated
from app.connectors import registry
from app.main import app
from tests.tools.service_helpers import (HUBSPOT_ENV, SMTP_ENV, TRELLO_ENV, FakeHubSpot, FakeService, FakeSmtp,
                                         FakeTrello, use)

GMAIL_ENV = {"EMAIL_CONNECTOR": "gmail", "GMAIL_ADDRESS": "agent.demo@gmail.com",
             "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"}
SLACK_ENV = {"NOTIFY_CONNECTOR": "slack", "SLACK_BOT_TOKEN": "jeton-slack-test", "SLACK_CHANNEL": "C0TEST"}
EMAIL = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"
TASK = "Crée une tâche pour Sara : relancer le client Atlas avant vendredi"
VALIDATOR = {"X-User-Token": "jeton-validateur-test"}


class FakeSlack(FakeService):
    """Slack répond 200 même en cas de refus : seul `ok` compte."""

    host = "slack.com"

    def __init__(self, error: str | None = None) -> None:
        super().__init__()
        self.error = error

    def answer(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "error": self.error} if self.error else {"ok": True})

    def texts(self) -> list[str]:
        return [json.loads(r.content)["text"] for r in self.requests if r.url.path.endswith("chat.postMessage")]


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _submit(client: TestClient, message: str) -> str:
    return client.post("/requests", json={"message": message, "user_id": "sara"}).json()["request_id"]


def _decide(client: TestClient, decision: str) -> None:
    approval = client.get("/approvals").json()[0]
    assert client.post(f"/approvals/{approval['id']}/decision", json={"decision": decision},
                       headers=VALIDATOR).status_code == 200


def _events(client: TestClient, request_id: str) -> list[dict]:
    return client.get("/audit", params={"request_id": request_id}).json()


def test_gmail_utilise_le_serveur_de_google(monkeypatch):
    use(monkeypatch, GMAIL_ENV)
    mailer = registry.email_client()
    assert (mailer.host, mailer.port, mailer.security) == ("smtp.gmail.com", 587, "starttls")
    assert (mailer.user, mailer.sender, mailer.password) == ("agent.demo@gmail.com", "agent.demo@gmail.com",
                                                             "abcdefghijklmnop")


def test_gmail_envoie_seulement_apres_approbation(client, monkeypatch):
    server = FakeSmtp()
    use(monkeypatch, GMAIL_ENV)
    monkeypatch.setattr(smtplib, "SMTP", server)
    _submit(client, EMAIL)
    assert server.steps == []
    _decide(client, "approve")
    assert [mail["To"] for mail in server.sent] == ["karim.haddad@exemple.com"]


def test_slack_previent_de_l_attente_puis_du_resultat(client, monkeypatch):
    slack = FakeSlack()
    use(monkeypatch, SLACK_ENV, slack)
    request_id = _submit(client, EMAIL)
    assert len(slack.texts()) == 1 and "Validation attendue" in slack.texts()[0]
    _decide(client, "approve")
    assert len(slack.texts()) == 2 and "terminée" in slack.texts()[1]
    assert json.loads(slack.requests[0].content)["channel"] == "C0TEST"
    assert slack.requests[0].headers["Authorization"] == "Bearer jeton-slack-test"
    assert [e["event"] for e in _events(client, request_id)].count("notification_sent") == 2


def test_slack_annonce_un_refus(client, monkeypatch):
    slack = FakeSlack()
    use(monkeypatch, SLACK_ENV, slack)
    _submit(client, EMAIL)
    _decide(client, "reject")
    assert "accordées : 0, refusées ou expirées : 1" in slack.texts()[1]


def test_slack_ne_recoit_ni_la_demande_ni_le_destinataire(client, monkeypatch):
    slack = FakeSlack()
    use(monkeypatch, SLACK_ENV, slack)
    _submit(client, EMAIL)
    _decide(client, "approve")
    assert not any(word in text for text in slack.texts() for word in ("karim", "réunion", "sara", "@"))


def test_slack_muet_sans_validation(client, monkeypatch):
    slack = FakeSlack()
    use(monkeypatch, SLACK_ENV, slack)
    _submit(client, TASK)
    assert slack.requests == []


@pytest.mark.parametrize("failure", ["refus", "panne", "incomplet"])
def test_une_panne_slack_ne_bloque_pas_la_demande(client, monkeypatch, failure):
    slack = FakeSlack("not_in_channel" if failure == "refus" else None)
    if failure == "panne":
        slack.failure = httpx.ReadTimeout("délai")
    use(monkeypatch, {**SLACK_ENV, **({"SLACK_CHANNEL": ""} if failure == "incomplet" else {})}, slack)
    request_id = _submit(client, EMAIL)
    _decide(client, "approve")
    assert client.get(f"/requests/{request_id}").json()["status"] == "done"
    failed = [e for e in _events(client, request_id) if e["event"] == "notification_failed"]
    assert len(failed) == 2 and "jeton-slack-test" not in json.dumps(failed)


def test_rien_ne_part_vers_slack_par_defaut(client):
    request_id = _submit(client, EMAIL)
    assert not [e for e in _events(client, request_id) if e["event"].startswith("notification")]


def test_force_simulated_coupe_slack(monkeypatch):
    use(monkeypatch, SLACK_ENV)
    force_simulated()
    assert registry.notify_client() is None


def test_health_annonce_slack(client, monkeypatch):
    use(monkeypatch, SLACK_ENV)
    assert client.get("/health").json()["connectors"]["notify"] == {"mode": "slack", "state": "configured"}


def test_liste_des_integrations_sans_secret(client, monkeypatch):
    use(monkeypatch, {**GMAIL_ENV, **SLACK_ENV, "SLACK_CHANNEL": ""})
    answer = client.get("/integrations")
    items = {item["key"]: item for item in answer.json()}
    assert list(items) == ["ollama", "gmail", "smtp", "imap", "slack", "trello", "hubspot"]
    assert items["gmail"] == {"key": "gmail", "state": "configured", "missing": []}
    assert items["slack"] == {"key": "slack", "state": "incomplete", "missing": ["SLACK_CHANNEL"]}
    assert items["ollama"]["state"] == items["smtp"]["state"] == items["trello"]["state"] == items["imap"]["state"] == "off"
    assert not any(secret in answer.text for secret in ("jeton-slack-test", "abcd", "agent.demo"))


def test_le_vrai_modele_est_annonce(client, monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setenv("LLM_MODEL", "qwen-test")
    assert client.get("/integrations").json()[0] == {"key": "ollama", "state": "configured", "missing": []}


def test_essai_de_connexion_reserve_au_validateur(client):
    assert client.post("/integrations/slack/test").status_code == 401
    assert client.post("/integrations/slack/test",
                       headers={"X-User-Token": "jeton-utilisateur-test"}).status_code == 403


@pytest.mark.parametrize("key", ["inconnu", "imap"])
def test_essai_d_un_service_sans_essai(client, key):
    assert client.post(f"/integrations/{key}/test", headers=VALIDATOR).status_code == 404


def test_essai_d_un_service_non_active(client):
    assert client.post("/integrations/slack/test", headers=VALIDATOR).json()["ok"] is False


@pytest.mark.parametrize("key, env, service", [
    ("slack", SLACK_ENV, FakeSlack), ("trello", TRELLO_ENV, FakeTrello), ("hubspot", HUBSPOT_ENV, FakeHubSpot)])
def test_essai_de_connexion_ne_modifie_rien(client, monkeypatch, key, env, service):
    fake = service()
    if key == "trello":
        original = fake.answer
        fake.answer = lambda r: (httpx.Response(200, json=[{"id": f"L{n}", "name": "x"} for n in (1, 2, 3)])
                                 if r.url.path.endswith("/lists") else original(r))
    use(monkeypatch, env, fake)
    assert client.post(f"/integrations/{key}/test", headers=VALIDATOR).json()["ok"] is True
    assert fake.requests and not any(r.url.path.endswith("chat.postMessage") for r in fake.requests)
    assert key == "slack" or fake.count("GET") == len(fake.requests)


def test_essai_trello_signale_une_liste_absente(client, monkeypatch):
    use(monkeypatch, TRELLO_ENV, FakeTrello())
    answer = client.post("/integrations/trello/test", headers=VALIDATOR).json()
    assert answer["ok"] is False and "liste" in answer["message"]


@pytest.mark.parametrize("key, env", [("gmail", GMAIL_ENV), ("smtp", SMTP_ENV)])
def test_essai_email_se_connecte_sans_envoyer(client, monkeypatch, key, env):
    server = FakeSmtp()
    use(monkeypatch, env)
    monkeypatch.setattr(smtplib, "SMTP", server)
    assert client.post(f"/integrations/{key}/test", headers=VALIDATOR).json()["ok"] is True
    assert "login" in server.steps and server.sent == []


def test_essai_email_identifiants_refuses(client, monkeypatch):
    server = FakeSmtp()
    server.failures["login"] = smtplib.SMTPAuthenticationError(535, b"refus")
    use(monkeypatch, GMAIL_ENV)
    monkeypatch.setattr(smtplib, "SMTP", server)
    answer = client.post("/integrations/gmail/test", headers=VALIDATOR).json()
    assert answer["ok"] is False and "identifiants refusés" in answer["message"]


def test_trello_ids_affiche_tableaux_listes_et_membres(monkeypatch, capsys):
    from scripts import trello_ids

    data = {"boards": [{"id": "B1", "name": "Démo"}], "lists": [{"id": "L1", "name": "À faire"}],
            "members": [{"id": "m1", "fullName": "Sara Benali"}]}
    fake = FakeTrello()
    fake.answer = lambda r: httpx.Response(200, json=data[r.url.path.rsplit("/", 1)[1]])
    use(monkeypatch, {"TRELLO_KEY": "cle-trello-test", "TRELLO_TOKEN": "jeton-trello-test"}, fake)
    assert trello_ids.main() == 0
    out = capsys.readouterr().out
    assert "TRELLO_BOARD_ID=B1" in out and "L1" in out and "Sara Benali" in out and "trello-test" not in out


def test_trello_ids_sans_cle(capsys):
    from scripts import trello_ids

    assert trello_ids.main() == 1 and "TRELLO_KEY" in capsys.readouterr().out
