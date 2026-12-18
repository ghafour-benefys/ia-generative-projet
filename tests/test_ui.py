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
    assert len(at.expander) == 6
