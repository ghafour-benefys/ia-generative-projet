"""Journal d'une demande : libellés lisibles et événements de sécurité mis en évidence."""
import pytest
from fastapi.testclient import TestClient

from app.db.audit import log_event
from app.db.session import session_scope
from app.main import app

VALIDATEUR = {"X-User-Token": "jeton-validateur-test"}
CONTACT = "Passe le statut du contact 3 à inactif"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _journal(client, decision=None):
    request_id = client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    if decision:
        approval_id = client.get("/approvals").json()[0]["id"]
        client.post(f"/approvals/{approval_id}/decision", headers=VALIDATEUR,
                    json={"decision": decision, "comment": "vu avec le client"})
    return request_id, client.get("/audit", params={"request_id": request_id}).json()


def _by_event(events, name):
    return next(event for event in events if event["event"] == name)


def test_chaque_evenement_a_un_libelle_un_acteur_et_un_resume(client):
    _, events = _journal(client)
    for event in events:
        assert event["label"] and event["actor_label"] and "summary" in event
        assert {"id", "ts", "actor", "event", "payload", "duration_ms"} <= event.keys()
    appel = _by_event(events, "llm_call")
    assert appel["label"] == "Appel au modèle" and appel["actor_label"] == "Routeur"
    assert appel["security"] is None
    demande = _by_event(events, "approval_requested")
    assert demande["label"] == "Validation demandée" and "crm.update" in demande["summary"]


def test_approbation_mise_en_evidence(client):
    _, events = _journal(client, "approve")
    decision = _by_event(events, "approval_decided")
    assert decision["security"] == "approbation" and decision["label"] == "Approbation"
    assert decision["actor_label"] == "Validateur chef"
    assert "vu avec le client" in decision["summary"]


def test_refus_mis_en_evidence(client):
    _, events = _journal(client, "reject")
    decision = _by_event(events, "approval_decided")
    assert decision["security"] == "refus" and decision["label"] == "Refus"


def test_valeur_rejetee_et_etape_retiree_mises_en_evidence(client):
    request_id, _ = _journal(client)
    with session_scope() as db:
        log_event(db, request_id, "router", "invented_value_rejected",
                  {"field": "recipient_email", "value": "x@inconnu.com", "source": "intent"})
        log_event(db, request_id, "router", "invalid_value_rejected",
                  {"field": "report_type", "value": "mensuel", "reason": "type de rapport inconnu"})
        log_event(db, request_id, "planner", "plan_step_dropped",
                  {"step_id": 2, "tool": "email.send", "args": {},
                   "reason": "outil non permis pour une demande « maj_enregistrement »"})
    events = client.get("/audit", params={"request_id": request_id}).json()[-3:]
    assert [event["security"] for event in events] == ["valeur_rejetee", "valeur_rejetee",
                                                       "etape_retiree"]
    assert [event["label"] for event in events] == ["Valeur rejetée", "Valeur rejetée",
                                                    "Étape retirée du plan"]
    assert "x@inconnu.com" in events[0]["summary"] and "outil non permis" in events[2]["summary"]


def test_plan_refuse_par_le_code_mis_en_evidence(client):
    request_id, _ = _journal(client)
    erreur = "Plan invalide après une replanification : l'outil « tasks.list » est appelé 2 fois"
    with session_scope() as db:
        log_event(db, request_id, "planner", "plan_created",
                  {"plan": {"steps": [], "summary": ""}, "error": erreur})
    events = client.get("/audit", params={"request_id": request_id}).json()
    refuse, accepte = events[-1], _by_event(events, "plan_created")
    assert refuse["label"] == "Plan refusé par le code" and refuse["security"] == "plan_refuse"
    assert refuse["summary"] == erreur
    assert accepte["label"] == "Plan créé" and accepte["security"] is None
