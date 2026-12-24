"""L'interface Streamlit se lance sans erreur, sur ses trois pages."""
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.main import app

UI = str(Path(__file__).resolve().parent.parent / "ui" / "streamlit_app.py")
PAGES = ["Assistant", "Validations", "Journal"]


@pytest.fixture
def api_client(monkeypatch):
    """Branche les appels httpx de l'interface sur l'API de test."""
    monkeypatch.setenv("API_URL", "http://api.test")
    with TestClient(app) as client:
        def fake_request(method, url, timeout=None, **kwargs):
            return client.request(method, url.removeprefix("http://api.test"), **kwargs)

        monkeypatch.setattr(httpx, "request", fake_request)
        yield client


def _run(page=None):
    at = AppTest.from_file(UI, default_timeout=30).run()
    if page:
        at.sidebar.radio[0].set_value(page).run()
    return at


@pytest.mark.parametrize("page", PAGES)
def test_pages_sans_erreur_meme_si_l_api_est_injoignable(monkeypatch, page):
    monkeypatch.setenv("API_URL", "http://127.0.0.1:9")
    at = _run(page)
    assert not at.exception
    assert at.header[0].value == page
    assert at.sidebar.radio[0].options == PAGES


def test_assistant_traite_une_demande(api_client):
    at = _run()
    at.chat_input[0].set_value("Crée une tâche pour Sara : relancer le client Atlas").run()
    assert not at.exception and not at.error
    messages = [m.markdown[0].value for m in at.chat_message]
    assert messages[0].startswith("Crée une tâche") and len(messages) == 2
    assert any("tasks.create" in m.value for m in at.markdown)


def test_validations_compteur_et_approbation(api_client):
    api_client.post("/requests", json={
        "message": "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion"})
    at = _run("Validations")
    assert not at.exception and at.metric[0].value == "1"
    assert at.subheader[0].value == "Envoyer un email à karim.haddad@exemple.com"
    next(b for b in at.button if b.label == "Approuver").click().run()
    at.run()  # le clic se termine par st.rerun() : on rejoue le script comme le ferait le navigateur
    assert not at.exception and at.metric[0].value == "0"
    assert api_client.get("/approvals").json() == []


def test_journal_affiche_la_chronologie(api_client):
    request_id = api_client.post("/requests", json={"message": "Crée une tâche : appeler Atlas"}
                                 ).json()["request_id"]
    at = _run("Journal")
    at.text_input[0].set_value(request_id).run()
    assert not at.exception and not at.error
    assert at.metric[0].label == "Durée moyenne des appels au LLM"
    assert len(at.expander) == 5


# --- retouches de la page Assistant -----------------------------------------------------------

ENVOI = "Envoie un email à karim.haddad@exemple.com pour confirmer la réunion de jeudi"
CONTACT = "Passe le statut du contact 3 à inactif"
VALIDATEUR = {"X-User-Token": "jeton-validateur-test"}


@pytest.fixture
def sans_relance(monkeypatch):
    """Neutralise l'attente et la relance périodique de la page (une demande en cours la rejoue)."""
    import time

    import streamlit

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    monkeypatch.setattr(streamlit, "rerun", lambda *args, **kwargs: None)


def _bulles(at):
    return [m.markdown[0].value for m in at.chat_message]


def _texte(at):
    return "\n".join(m.value for m in at.markdown)


def _reprendre(at, request_id):
    champ = next(t for t in at.sidebar.text_input if t.label.startswith("Reprendre"))
    champ.set_value(request_id).run()


def _decider(api_client, decision):
    approval_id = api_client.get("/approvals").json()[0]["id"]
    reponse = api_client.post(f"/approvals/{approval_id}/decision", json={"decision": decision},
                              headers=VALIDATEUR)
    assert reponse.status_code == 200


def test_assistant_attente_decrite_en_clair_et_bouton_vers_validations(api_client, sans_relance):
    api_client.post("/requests", json={"message": CONTACT})
    at = _run()
    at.chat_input[0].set_value(ENVOI).run()
    assert not at.exception and not at.error
    assert _bulles(at)[1] == "Envoyer un email à karim.haddad@exemple.com — en attente de validation"
    assert "Une action sensible attend" not in _texte(at)
    next(b for b in at.button if b.label == "Ouvrir la page Validations").click().run()
    assert at.header[0].value == "Validations" and at.metric[0].value == "2"
    assert [s.value for s in at.subheader] == ["Envoyer un email à karim.haddad@exemple.com"]
    next(b for b in at.button if b.label == "Voir toutes les validations").click().run()
    assert len(at.subheader) == 2


def test_assistant_confirmation_precise_d_une_modification(api_client, sans_relance):
    request_id = api_client.post("/requests", json={"message": CONTACT}).json()["request_id"]
    _decider(api_client, "approve")
    at = _run()
    _reprendre(at, request_id)
    assert _bulles(at) == [CONTACT, "Contact n° 3 (Claire Dupont) : statut actif → inactif."]
    assert "a été mis à jour" not in _texte(at)


def test_assistant_email_envoye_avec_la_mention_simulation(api_client, sans_relance):
    request_id = api_client.post("/requests", json={"message": ENVOI}).json()["request_id"]
    _decider(api_client, "approve")
    at = _run()
    _reprendre(at, request_id)
    assert "Email envoyé (simulation) à karim.haddad@exemple.com" in _bulles(at)[1]


def test_assistant_raisonnement_sous_chaque_demande(api_client, sans_relance):
    at = _run()
    at.chat_input[0].set_value("Crée une tâche pour Sara : relancer le client Atlas").run()
    at.chat_input[0].set_value(ENVOI).run()
    blocs = [e for e in at.expander if e.label == "Raisonnement de l'agent"]
    assert len(blocs) == 2
    premier = "\n".join(m.value for m in blocs[0].markdown)
    assert "Intention détectée" in premier and "creer_tache" in premier
    assert "assignee" in premier and "Sara" in premier
    assert "tasks.create" in premier and "risque moyen" in premier and "faite" in premier
    second = "\n".join(m.value for m in blocs[1].markdown)
    assert "email.send" in second and "risque élevé" in second
    assert "en attente de validation" in second


def test_assistant_affiche_une_etape_retiree_avec_sa_raison(api_client, sans_relance):
    from app.db.audit import log_event
    from app.db.session import session_scope

    request_id = api_client.post(
        "/requests", json={"message": "Crée une tâche : appeler Atlas"}).json()["request_id"]
    with session_scope() as db:
        log_event(db, request_id, "planner", "plan_step_dropped",
                  {"step_id": 2, "tool": "email.send", "args": {},
                   "reason": "outil non permis pour une demande « creer_tache »"})
    at = _run()
    _reprendre(at, request_id)
    texte = _texte(at)
    assert "retirée" in texte and "email.send" in texte
    assert "outil non permis pour une demande « creer_tache »" in texte


def test_assistant_indicateur_de_progression_pendant_le_traitement(api_client, sans_relance):
    from app.db.requests import create_request

    request_id = create_request("Crée une tâche : appeler Atlas", "chat", "demo")
    at = _run()
    _reprendre(at, request_id)
    assert not at.exception
    assert at.status[0].label.startswith("Analyse de la demande")
    etapes = "\n".join(m.value for m in at.status[0].markdown)
    for etape in ("Analyse de la demande", "Préparation du plan", "Exécution"):
        assert etape in etapes


@pytest.mark.parametrize("page", PAGES)
def test_bandeau_de_simulation_sur_chaque_page(api_client, page):
    at = _run(page)
    assert any("simulés" in c.value for c in at.caption)
