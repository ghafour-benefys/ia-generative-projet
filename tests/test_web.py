"""Serveur de l'interface React : relais vers l'API et secret des jetons."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db.session import init_db
from app.main import app as api
from web.server import create_app

TOKENS = ("jeton-validateur-test", "jeton-utilisateur-test")
EMAIL = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"


@pytest.fixture
def web() -> TestClient:
    """Interface reliée à l'API en mémoire, sur une base vierge."""
    init_db()
    return TestClient(create_app(httpx.ASGITransport(app=api)))


def _submit(web: TestClient, message: str, profile: str = "sara") -> str:
    """Soumet une demande au nom d'un profil et renvoie son identifiant."""
    answer = web.post("/api/requests", headers={"X-Profile": profile},
                      json={"message": message, "channel": "chat", "user_id": profile})
    assert answer.status_code == 202
    return answer.json()["request_id"]


def _pending(web: TestClient) -> dict:
    """Seule validation en attente."""
    items = web.get("/api/approvals", params={"status": "pending"}).json()
    assert len(items) == 1
    return items[0]


def test_profils_sans_jeton(web):
    """Le navigateur reçoit les noms et les rôles, jamais un jeton."""
    answer = web.get("/api/profiles")
    assert answer.json() == [{"user_id": "chef", "role": "validateur"},
                             {"user_id": "sara", "role": "utilisateur"}]
    assert not any(token in answer.text for token in TOKENS)


def test_profil_de_repli_sans_utilisateurs(web, monkeypatch):
    """Sans `USER_TOKENS`, un profil sans rôle peut demander mais pas décider."""
    monkeypatch.setenv("USER_TOKENS", "")
    assert web.get("/api/profiles").json() == [{"user_id": "demo", "role": None}]
    _submit(web, EMAIL, "demo")
    answer = web.post(f"/api/approvals/{_pending(web)['id']}/decision", headers={"X-Profile": "demo"},
                      json={"decision": "approve"})
    assert answer.status_code == 401


def test_parcours_email_approuve(web):
    """Demande de Sara, décision du validateur, envoi simulé."""
    request_id = _submit(web, EMAIL)
    answer = web.post(f"/api/approvals/{_pending(web)['id']}/decision", headers={"X-Profile": "chef"},
                      json={"decision": "approve"})
    assert answer.status_code == 200 and answer.json()["decided_by"] == "chef"
    detail = web.get(f"/api/requests/{request_id}").json()
    assert detail["status"] == "done"
    assert "Email envoyé (simulation)" in detail["display"]["answer"]
    events = web.get("/api/audit", params={"request_id": request_id}).json()
    assert "approval_decided" in [event["event"] for event in events]


def test_utilisateur_ne_peut_pas_decider(web):
    """Le refus de l'API est transmis tel quel : le relais n'élargit aucun droit."""
    _submit(web, EMAIL)
    answer = web.post(f"/api/approvals/{_pending(web)['id']}/decision", headers={"X-Profile": "sara"},
                      json={"decision": "approve"})
    assert answer.status_code == 403
    assert _pending(web)["status"] == "pending"


@pytest.mark.parametrize("headers", [{}, {"X-Profile": "inconnu"}, {"X-Profile": "demo"},
                                     {"X-User-Token": "jeton-validateur-test"}])
def test_ecriture_sans_profil_connu_refusee(web, headers):
    """Sans profil connu, rien n'est transmis, même avec un jeton envoyé par le navigateur."""
    answer = web.post("/api/requests", json={"message": "bonjour"}, headers=headers)
    assert answer.status_code == 403


@pytest.mark.parametrize("path", ["tools", "channels/webhook", "docs", "requests/../docs"])
def test_routes_hors_interface_non_relayees(web, path):
    """Seules les routes utilisées par l'écran sont relayées."""
    assert web.get(f"/api/{path}").status_code == 404


def test_api_arretee(monkeypatch):
    """Une API arrêtée donne une erreur claire, pas une trace."""
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refusé", request=request)

    answer = TestClient(create_app(httpx.MockTransport(down))).get("/api/health")
    assert answer.status_code == 502 and answer.json()["detail"] == "API injoignable"
