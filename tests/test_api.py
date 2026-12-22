"""Tests des 9 routes de l'API (client httpx de test, LLM simulé)."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import llm
from app.db.models import Approval, Contact, EmailDraft, Task, utcnow
from app.db.session import session_scope
from app.main import app

VALIDATEUR = {"X-User-Token": "jeton-validateur-test"}
ENVOI = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _post(client, message, **extra):
    response = client.post("/requests", json={"message": message, "user_id": "sara", **extra})
    assert response.status_code == 202
    return response.json()["request_id"]


def test_health(client):
    assert client.get("/health").json() == {"api": "ok", "db": "ok", "llm": "ok"}


def test_health_signale_la_panne_du_llm(client):
    class EnPanne:
        def is_available(self):
            return False

    llm.set_llm(EnPanne())
    assert client.get("/health").json()["llm"] == "unavailable"


def test_tools_catalogue_et_risques(client):
    tools = {tool["name"]: tool for tool in client.get("/tools").json()}
    assert len(tools) == 11
    assert tools["email.send"]["risk"] == "eleve" and tools["tasks.list"]["risk"] == "faible"
    assert "title" in tools["tasks.create"]["args_schema"]["properties"]


def test_post_request_forme_de_la_reponse(client):
    body = client.post("/requests", json={"message": "Crée une tâche : appeler Atlas",
                                          "channel": "chat", "user_id": "sara"}).json()
    assert set(body) == {"request_id", "status", "question", "answer"}
    assert body["status"] == "received"


def test_post_request_puis_etat_complet(client):
    request_id = _post(client, "Crée une tâche pour Sara : relancer le client Atlas")
    detail = client.get(f"/requests/{request_id}").json()
    assert detail["status"] == "done" and detail["answer"]
    assert detail["intent"]["intent"] == "creer_tache"
    assert detail["plan"]["steps"][0]["tool"] == "tasks.create"
    assert detail["results"][0]["status"] == "done" and detail["user_id"] == "sara"
    with session_scope() as db:
        assert db.scalars(select(Task)).one().title == "Relancer le client Atlas"


def test_post_request_invalide(client):
    assert client.post("/requests", json={"message": ""}).status_code == 422
    assert client.post("/requests", json={"message": "x", "channel": "fax"}).status_code == 422


def test_get_request_inconnue(client):
    assert client.get("/requests/inconnue").status_code == 404


def test_clarification_par_reply(client):
    request_id = _post(client, "Génère le rapport des ventes")
    detail = client.get(f"/requests/{request_id}").json()
    assert detail["status"] == "clarifying" and "period_start" in detail["question"]
    reply = client.post(f"/requests/{request_id}/reply",
                        json={"message": "du 2026-11-01 au 2026-11-30"})
    assert reply.status_code == 202 and set(reply.json()) == {"request_id", "status", "question", "answer"}
    detail = client.get(f"/requests/{request_id}").json()
    assert detail["status"] == "done" and detail["question"] is None
    assert detail["plan"]["steps"][0]["tool"] == "reports.generate"


def test_reply_refusee_hors_clarification(client):
    request_id = _post(client, "Crée une tâche : appeler Atlas")
    assert client.post(f"/requests/{request_id}/reply", json={"message": "x"}).status_code == 409
    assert client.post("/requests/inconnue/reply", json={"message": "x"}).status_code == 404


def test_file_des_validations_et_approbation(client):
    request_id = _post(client, ENVOI)
    assert client.get(f"/requests/{request_id}").json()["status"] == "awaiting_approval"
    pending = client.get("/approvals", params={"status": "pending"}).json()
    assert len(pending) == 1
    item = pending[0]
    assert item["tool"] == "email.send" and item["raw_message"] == ENVOI
    assert item["action"] == "Envoyer un email à karim.haddad@exemple.com"
    assert item["email"]["subject"] and item["email"]["body"]
    decision = client.post(f"/approvals/{item['id']}/decision", json={"decision": "approve"},
                           headers=VALIDATEUR)
    assert decision.status_code == 200
    assert decision.json()["status"] == "approved" and decision.json()["resumed"] is True
    assert decision.json()["decided_by"] == "chef"
    assert client.get(f"/requests/{request_id}").json()["status"] == "done"
    assert client.get("/approvals").json() == []
    with session_scope() as db:
        assert db.scalars(select(EmailDraft)).one().status == "envoye"


def test_validation_affiche_les_valeurs_avant_et_apres(client):
    _post(client, "Passe le statut du contact 3 à inactif")
    item = client.get("/approvals").json()[0]
    assert item["action"] == "Modifier l'enregistrement contact n° 3"
    assert item["before"]["status"] == "actif" and item["after"] == {"status": "inactif"}


def test_decision_modifier(client):
    request_id = _post(client, "Passe le statut du contact 3 à inactif")
    approval_id = client.get("/approvals").json()[0]["id"]
    edited = {"record_type": "contact", "record_id": 3, "fields": {"status": "prospect"}}
    response = client.post(f"/approvals/{approval_id}/decision",
                           json={"decision": "edit", "edited_args": edited, "comment": "plutôt prospect"},
                           headers=VALIDATEUR)
    assert response.json()["status"] == "edited"
    assert client.get(f"/requests/{request_id}").json()["status"] == "done"
    with session_scope() as db:
        assert db.get(Contact, 3).status == "prospect"


def test_decision_refuser(client):
    request_id = _post(client, "Passe le statut du contact 3 à inactif")
    approval_id = client.get("/approvals").json()[0]["id"]
    client.post(f"/approvals/{approval_id}/decision", json={"decision": "reject"},
                headers=VALIDATEUR)
    detail = client.get(f"/requests/{request_id}").json()
    assert detail["status"] == "rejected" and detail["results"][0]["status"] == "rejected"
    assert client.get("/approvals", params={"status": "rejected"}).json()[0]["id"] == approval_id
    with session_scope() as db:
        assert db.get(Contact, 3).status == "actif"


def test_decisions_en_erreur(client):
    _post(client, "Passe le statut du contact 3 à inactif")
    approval_id = client.get("/approvals").json()[0]["id"]
    url = f"/approvals/{approval_id}/decision"
    assert client.post(url, json={"decision": "valider"}, headers=VALIDATEUR).status_code == 422
    assert client.post(url, json={"decision": "edit"}, headers=VALIDATEUR).status_code == 409
    assert client.post("/approvals/9999/decision", json={"decision": "approve"}, headers=VALIDATEUR).status_code == 404
    assert client.post(url, json={"decision": "approve"}, headers=VALIDATEUR).status_code == 200
    assert client.post(url, json={"decision": "reject"}, headers=VALIDATEUR).status_code == 409


def test_expiration_declenchee_par_la_consultation(client):
    request_id = _post(client, "Passe le statut du contact 3 à inactif")
    with session_scope() as db:
        db.scalars(select(Approval)).one().created_at = utcnow() - timedelta(hours=30)
    assert client.get("/approvals").json() == []
    assert client.get("/approvals", params={"status": "expired"}).json()[0]["request_id"] == request_id
    assert client.get(f"/requests/{request_id}").json()["status"] == "rejected"


def test_audit_d_une_demande(client):
    request_id = _post(client, "Crée une tâche : appeler Atlas")
    events = client.get("/audit", params={"request_id": request_id}).json()
    assert [e["event"] for e in events] == ["llm_call", "llm_call", "plan_created", "tool_called",
                                            "answer_sent"]
    assert events[0]["actor"] == "router" and events[0]["duration_ms"] is not None
    assert client.get("/audit").status_code == 422
    assert client.get("/audit", params={"request_id": "autre"}).json() == []


def test_audit_sans_route_de_modification(client):
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/audit", params={"request_id": "x"}).status_code == 405


def test_webhook_avec_jeton(client):
    response = client.post("/webhooks/inbound", json={"message": "Crée une tâche : appeler Atlas"},
                           headers={"X-Webhook-Token": "jeton-test"})
    assert response.status_code == 202 and set(response.json()) == {"request_id"}
    detail = client.get(f"/requests/{response.json()['request_id']}").json()
    assert detail["channel"] == "webhook" and detail["status"] == "done"


def test_webhook_sans_jeton_valide(client):
    body = {"message": "Crée une tâche : appeler Atlas"}
    assert client.post("/webhooks/inbound", json=body).status_code == 401
    assert client.post("/webhooks/inbound", json=body,
                       headers={"X-Webhook-Token": "faux"}).status_code == 401
    with session_scope() as db:
        assert db.scalars(select(Task)).all() == []


def test_webhook_desactive_si_jeton_non_configure(client, monkeypatch):
    monkeypatch.setenv("WEBHOOK_TOKEN", "")
    response = client.post("/webhooks/inbound", json={"message": "x"},
                           headers={"X-Webhook-Token": ""})
    assert response.status_code == 401
