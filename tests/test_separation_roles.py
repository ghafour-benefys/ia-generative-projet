"""Séparation des rôles (section 16) : option qui interdit de valider sa propre demande."""
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

CHEF = {"X-User-Token": "jeton-validateur-test"}
SARA = {"X-User-Token": "jeton-utilisateur-test"}
ADJOINT = {"X-User-Token": "jeton-adjoint-test"}
CONTACT = "Passe le statut du contact 3 à inactif"
INCOMPLETE = "Crée une tâche"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ROLE_SEPARATION", "true")
    monkeypatch.setenv("USER_TOKENS", "chef:validateur:jeton-validateur-test,"
                                      "adjoint:validateur:jeton-adjoint-test,"
                                      "sara:utilisateur:jeton-utilisateur-test")
    with TestClient(app) as test_client:
        yield test_client


def _submit(client, headers, message=CONTACT, **extra):
    response = client.post("/requests", json={"message": message, **extra}, headers=headers)
    assert response.status_code == 202
    return response.json()["request_id"]


def _decide(client, headers, decision, **extra):
    approval = client.get("/approvals").json()[0]
    return client.post(f"/approvals/{approval['id']}/decision", headers=headers,
                       json={"decision": decision, **extra})


@pytest.mark.parametrize("decision, extra", [
    ("approve", {}),
    ("edit", {"edited_args": {"record_type": "contact", "record_id": 3, "fields": {"status": "x"}}}),
])
def test_impossible_de_valider_sa_propre_demande(client, decision, extra):
    request_id = _submit(client, CHEF)
    response = _decide(client, CHEF, decision, **extra)
    assert response.status_code == 403 and "propre demande" in response.json()["detail"]
    assert client.get(f"/requests/{request_id}").json()["status"] == "awaiting_approval"
    assert len(client.get("/approvals").json()) == 1


def test_un_autre_validateur_peut_approuver(client):
    request_id = _submit(client, CHEF)
    assert _decide(client, ADJOINT, "approve").status_code == 200
    assert client.get(f"/requests/{request_id}").json()["status"] == "done"


def test_refuser_sa_propre_demande_reste_possible(client):
    _submit(client, CHEF)
    assert _decide(client, CHEF, "reject").status_code == 200


def test_l_auteur_vient_du_jeton_pas_du_message(client):
    """Un validateur ne contourne pas la règle en signant sa demande du nom d'un autre."""
    request_id = _submit(client, CHEF, user_id="sara")
    assert client.get(f"/requests/{request_id}").json()["user_id"] == "chef"
    assert _decide(client, CHEF, "approve").status_code == 403


@pytest.mark.parametrize("headers", [{}, {"X-User-Token": "inconnu"}])
def test_demande_sans_jeton_valide_refusee(client, headers):
    assert client.post("/requests", json={"message": CONTACT}, headers=headers).status_code == 401


def test_un_validateur_ne_repond_pas_a_la_place_de_l_auteur(client):
    """Sinon il écrirait lui-même le contenu d'une demande qu'il peut approuver."""
    request_id = _submit(client, SARA, INCOMPLETE)
    url, body = f"/requests/{request_id}/reply", {"message": "Relancer Atlas"}
    assert client.post(url, json=body).status_code == 401
    assert client.post(url, json=body, headers=CHEF).status_code == 403
    assert client.get(f"/requests/{request_id}").json()["status"] == "clarifying"
    assert client.post(url, json=body, headers=SARA).status_code == 202


def test_un_validateur_repond_a_sa_propre_question(client):
    request_id = _submit(client, CHEF, INCOMPLETE)
    assert client.post(f"/requests/{request_id}/reply", json={"message": "Relancer Atlas"},
                       headers=CHEF).status_code == 202


def test_la_file_signale_que_l_option_est_active(client):
    _submit(client, SARA)
    assert client.get("/approvals").json()[0]["role_separation"] is True


def test_option_desactivee_par_defaut_rien_ne_change(client, monkeypatch):
    monkeypatch.delenv("ROLE_SEPARATION")
    request_id = client.post("/requests", json={"message": CONTACT, "user_id": "chef"}
                             ).json()["request_id"]
    assert client.get("/approvals").json()[0]["role_separation"] is False
    assert _decide(client, CHEF, "approve").status_code == 200
    assert client.get(f"/requests/{request_id}").json()["status"] == "done"


@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), ("Oui", True),
                                             ("false", False), ("0", False), ("non", False), ("", False)])
def test_valeurs_acceptees(monkeypatch, value, expected):
    monkeypatch.setenv("ROLE_SEPARATION", value)
    assert get_settings().role_separation is expected


def test_valeur_inconnue_signalee_au_lieu_de_desactiver_la_regle(monkeypatch):
    monkeypatch.setenv("ROLE_SEPARATION", "ture")
    with pytest.raises(ValueError, match="ROLE_SEPARATION"):
        get_settings()
