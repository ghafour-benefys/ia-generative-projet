"""Réglages des connecteurs, `/health`, bandeau de l'interface et ajout de colonne."""
from __future__ import annotations

import smtplib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.api.display import _email_sent
from app.config import force_simulated, get_settings
from app.connectors import registry
from app.db.session import get_engine, init_db
from app.main import app
from tests.test_ui import _run, api_client  # noqa: F401
from tests.tools.service_helpers import SECRETS, SMTP_ENV, TRELLO_ENV, FakeSmtp, use


def test_tout_est_simule_par_defaut():
    assert (registry.email_client(), registry.tasks_client(), registry.crm_client()) == (None, None, None)


@pytest.mark.parametrize("name", ["EMAIL_CONNECTOR", "TASKS_CONNECTOR", "CRM_CONNECTOR", "SMTP_SECURITY"])
def test_valeur_inconnue_refusee(monkeypatch, name):
    monkeypatch.setenv(name, "autre")
    with pytest.raises(ValueError, match=name):
        get_settings()


def test_force_simulated(monkeypatch):
    use(monkeypatch, {**SMTP_ENV, **TRELLO_ENV, "CRM_CONNECTOR": "hubspot"})
    force_simulated()
    assert (registry.email_client(), registry.tasks_client(), registry.crm_client()) == (None, None, None)


def test_health_annonce_les_connecteurs_sans_secret(monkeypatch):
    use(monkeypatch, {**SMTP_ENV, **TRELLO_ENV, "TRELLO_BOARD_ID": ""})
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.json()["connectors"] == {
        "email": {"mode": "smtp", "state": "configured"}, "tasks": {"mode": "trello", "state": "incomplete"},
        "crm": {"mode": "simulated", "state": "configured"}}
    assert not any(secret in response.text for secret in SECRETS)


def test_bandeau_annonce_les_services_reels(api_client, monkeypatch):  # noqa: F811
    use(monkeypatch, SMTP_ENV)
    at = _run()
    assert any("Services réels actifs : emails (smtp)" in item.value for item in at.warning)
    assert not any("aucun email" in item.value for item in at.caption)


def test_demande_complete_l_email_ne_part_qu_apres_l_approbation(monkeypatch):
    server = FakeSmtp()
    use(monkeypatch, SMTP_ENV)
    monkeypatch.setattr(smtplib, "SMTP", server)
    message = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"
    with TestClient(app) as client:
        request_id = client.post("/requests", json={"message": message, "user_id": "sara"}).json()["request_id"]
        assert server.steps == []
        approval = client.get("/approvals", params={"status": "pending"}).json()[0]
        answer = client.post(f"/approvals/{approval['id']}/decision", json={"decision": "approve"},
                             headers={"X-User-Token": "jeton-validateur-test"})
        state = client.get(f"/requests/{request_id}").json()
    assert answer.status_code == 200 and state["status"] == "done"
    assert [mail["To"] for mail in server.sent] == ["karim.haddad@exemple.com"]


def test_mention_simulation_retiree_apres_un_envoi_reel():
    step = {"id": 1, "tool": "email.send", "args": {}, "depends_on": []}
    assert "(simulation)" in _email_sent({"to": "a@b.fr"}, step, [step])
    assert "simulation" not in _email_sent({"to": "a@b.fr", "external_id": "<x@y>"}, step, [step])


def test_colonne_ajoutee_a_une_base_existante():
    init_db()
    with get_engine().begin() as connection:
        connection.execute(text("ALTER TABLE email_drafts DROP COLUMN external_id"))
    init_db()
    init_db()
    assert "external_id" in {column["name"] for column in inspect(get_engine()).get_columns("email_drafts")}
