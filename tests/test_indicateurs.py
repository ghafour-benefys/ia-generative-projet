"""Indicateurs calculés à partir du journal d'audit (section 17)."""
import pytest
from fastapi.testclient import TestClient

from app.db.audit import log_event
from app.db.session import session_scope
from app.indicators import compute_indicators
from app.main import app

VALIDATEUR = {"X-User-Token": "jeton-validateur-test"}
CONTACT = "Passe le statut du contact 3 à inactif"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _decision(db, request_id, decision):
    log_event(db, request_id, "user:chef", "approval_decided", {"step_id": 1, "decision": decision})


def test_journal_vide_aucun_taux(db):
    """Sans mesure, un taux est absent : 0 % ferait croire à un résultat."""
    result = compute_indicators(db)
    assert result["requests"] == 0
    assert result["llm"] == {"calls": 0, "average_ms": None, "retries": 0, "retry_rate": None}
    assert result["clarification"] == {"requests": 0, "rate": None}
    assert result["approvals"] == {"decisions": 0, "approved": 0, "edited": 0, "rejected": 0,
                                   "expired": 0, "approval_rate": None, "refusal_rate": None}
    assert result["tools"] == {"calls": 0, "failures": 0, "failure_rate": None}


def test_appels_au_modele_duree_moyenne_et_taux_de_relance(db):
    log_event(db, "a", "router", "llm_retry", {}, 100)
    for ms in (200, 300, 600):
        log_event(db, "a", "router", "llm_call", {}, ms)
    assert compute_indicators(db)["llm"] == {"calls": 4, "average_ms": 300, "retries": 1,
                                             "retry_rate": 0.25}


def test_clarification_comptee_une_fois_par_demande(db):
    """Deux questions pour une même demande ne comptent qu'une fois ; la réponse finale ne compte pas."""
    log_event(db, "a", "clarifier", "answer_sent", {"question": "Quel titre ?"})
    log_event(db, "a", "clarifier", "answer_sent", {"question": "Pour qui ?"})
    log_event(db, "a", "summarizer", "answer_sent", {"answer": "Fait."})
    log_event(db, "b", "summarizer", "answer_sent", {"answer": "Fait."})
    result = compute_indicators(db)
    assert result["requests"] == 2
    assert result["clarification"] == {"requests": 1, "rate": 0.5}


def test_approbations_et_refus_une_expiration_compte_comme_un_refus(db):
    for decision in ("approved", "approved", "edited", "rejected", "expired"):
        _decision(db, "a", decision)
    assert compute_indicators(db)["approvals"] == {
        "decisions": 5, "approved": 2, "edited": 1, "rejected": 1, "expired": 1,
        "approval_rate": 0.6, "refusal_rate": 0.4}


def test_taux_d_echec_des_outils(db):
    for _ in range(3):
        log_event(db, "a", "tool:tasks.list", "tool_called", {"step_id": 1})
    log_event(db, "a", "tool:crm.get", "tool_failed", {"step_id": 2, "error": "introuvable"})
    assert compute_indicators(db)["tools"] == {"calls": 4, "failures": 1, "failure_rate": 0.25}


def test_evenement_sans_demande_ignore_dans_le_nombre_de_demandes(db):
    log_event(db, None, "system", "llm_call", {}, 50)
    assert compute_indicators(db)["requests"] == 0


def test_route_apres_de_vraies_demandes(client):
    client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"})
    client.post("/requests", json={"message": CONTACT})
    approval_id = client.get("/approvals").json()[0]["id"]
    client.post(f"/approvals/{approval_id}/decision", headers=VALIDATEUR, json={"decision": "reject"})
    result = client.get("/indicators").json()
    assert result["requests"] == 2 and result["llm"]["calls"] > 0
    assert result["clarification"]["rate"] == 0
    assert result["approvals"]["rejected"] == 1 and result["approvals"]["refusal_rate"] == 1
    assert result["tools"] == {"calls": 1, "failures": 0, "failure_rate": 0}


def test_route_en_lecture_seule_et_sans_contenu_des_demandes(client):
    client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"})
    with session_scope() as db:
        before = compute_indicators(db)
    response = client.get("/indicators")
    assert response.json() == before and "Atlas" not in response.text
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/indicators").status_code == 405


def test_details_durees_par_agent_outils_et_jours(db):
    for ms in (100, 200, 300, 400, 1000):
        log_event(db, "a", "router", "llm_call", {}, ms)
    log_event(db, "b", "planner", "llm_retry", {}, 50)
    log_event(db, "b", "tool:crm.get", "tool_failed", {"error": "introuvable"})
    log_event(db, "b", "tool:crm.get", "tool_called", {})
    details = compute_indicators(db)["details"]
    assert details["agents"] == [
        {"agent": "planner", "calls": 1, "min_ms": 50, "q1_ms": 50, "median_ms": 50, "q3_ms": 50, "max_ms": 50},
        {"agent": "router", "calls": 5, "min_ms": 100, "q1_ms": 200, "median_ms": 300, "q3_ms": 400,
         "max_ms": 1000}]
    assert details["tools"] == [{"tool": "crm.get", "calls": 2, "failures": 1}]
    assert [day["requests"] for day in details["days"]] == [2]


def test_details_vides_sans_aucun_evenement(db):
    assert compute_indicators(db)["details"] == {"agents": [], "tools": [], "days": []}
