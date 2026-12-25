"""Échauffement au démarrage : le modèle se charge en arrière-plan, les demandes attendent, rien ne casse."""
import logging
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import llm, warmup
from app.config import get_settings
from app.main import app
from app.schemas import Intent

VALIDE = '{"intent": "autre", "confidence": 0.9, "entities": {}}'
MODELE = "modele:test"
ATTENTE_S = 5


class FauxOllama:
    """Remplace `ollama.Client` : note chaque appel avec le délai du client qui l'a fait."""

    def __init__(self) -> None:
        self.charges, self.appels, self.verrou = [], [], threading.Event()
        self.verrou.set()
        self.pannes: list[Exception] = []
        self.panne_ps: Exception | None = None

    def client(self, host: str, timeout: float) -> SimpleNamespace:
        """Fabrique un client lié à son délai."""
        return SimpleNamespace(ps=self._ps, list=lambda: [],
                               chat=lambda **k: self._chat(timeout, k),
                               generate=lambda **k: self._generate(timeout, k))

    def _ps(self):
        if self.panne_ps:
            raise self.panne_ps
        return SimpleNamespace(models=[SimpleNamespace(model=name) for name in self.charges])

    def _generate(self, timeout, kwargs):
        self.appels.append(("generate", timeout, kwargs))
        if self.pannes:
            raise self.pannes.pop(0)
        self.charges.append(kwargs["model"])

    def _chat(self, timeout, kwargs):
        self.appels.append(("chat", timeout, kwargs))
        self.verrou.wait(ATTENTE_S)
        if self.pannes:
            raise self.pannes.pop(0)
        return SimpleNamespace(message=SimpleNamespace(content=VALIDE), done_reason="stop")

    def types(self) -> list[tuple[str, float]]:
        """Nature et délai de chaque appel, dans l'ordre."""
        return [(kind, timeout) for kind, timeout, _ in self.appels]


@pytest.fixture
def faux(monkeypatch):
    """Backend réel, service simulé, nouvelles tentatives sans attente."""
    service = FauxOllama()
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    monkeypatch.setenv("LLM_MODEL", MODELE)
    monkeypatch.delenv("LLM_TIMEOUT_S", raising=False)
    monkeypatch.delenv("LLM_LOAD_TIMEOUT_S", raising=False)
    monkeypatch.setattr(llm.ollama, "Client", service.client)
    monkeypatch.setattr(warmup, "RETRY_DELAY_S", 0)
    yield service
    service.verrou.set()
    assert llm.wait_for_warmup(ATTENTE_S), "l'échauffement ne s'est pas terminé"


def _appel():
    return llm.call_structured("sys", "<demande>x</demande>", Intent)


def test_delai_de_chargement_configurable(monkeypatch):
    assert get_settings().llm_load_timeout_s == 600
    monkeypatch.setenv("LLM_LOAD_TIMEOUT_S", "42")
    assert get_settings().llm_load_timeout_s == 42


def test_rien_a_faire_avec_le_llm_simule():
    assert warmup.start_warmup() is None
    assert not llm.is_warming_up()


def test_demarrage_non_retarde_et_health_loading(faux):
    faux.verrou.clear()
    started = time.perf_counter()
    with TestClient(app) as client:
        assert time.perf_counter() - started < ATTENTE_S
        assert client.get("/health").json() == {"api": "ok", "db": "ok", "llm": "loading"}
        faux.verrou.set()
        assert llm.wait_for_warmup(ATTENTE_S)
        assert client.get("/health").json()["llm"] == "ok"


def test_echauffement_lit_le_prompt_de_chaque_agent_avec_le_delai_long(faux):
    warmup.start_warmup().join(ATTENTE_S)
    assert faux.types() == [("generate", 600)] + [("chat", 600)] * len(warmup.agent_prompts())
    assert {kwargs["model"] for _, _, kwargs in faux.appels} == {MODELE}
    lus = [kwargs["messages"][0]["content"] for kind, _, kwargs in faux.appels if kind == "chat"]
    assert lus == list(warmup.agent_prompts().values())


def test_une_demande_attend_la_fin_de_l_echauffement(faux):
    faux.verrou.clear()
    warmup.start_warmup()
    resultats = []
    demande = threading.Thread(target=lambda: resultats.append(_appel()))
    demande.start()
    demande.join(0.3)
    assert demande.is_alive() and resultats == []
    faux.verrou.set()
    demande.join(ATTENTE_S)
    assert resultats[0].intent.value == "autre"
    assert faux.types()[-1] == ("chat", 120), "la demande passe en dernier, avec le délai normal"


def test_modele_deja_charge_delai_normal_sans_rechargement(faux):
    faux.charges.append(MODELE)
    _appel()
    assert faux.types() == [("chat", 120)]


def test_modele_decharge_recharge_avec_le_delai_long(faux):
    _appel()
    assert faux.types() == [("generate", 600), ("chat", 120)]
    charge = faux.appels[0][2]
    assert charge["options"]["num_ctx"] == faux.appels[1][2]["options"]["num_ctx"]
    assert charge["keep_alive"] == "30m"


def test_nom_de_modele_sans_etiquette_reconnu_comme_latest(faux, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "modele")
    faux.charges.append("modele:latest")
    _appel()
    assert faux.types() == [("chat", 120)]


def test_ps_en_panne_garde_le_comportement_normal(faux):
    faux.panne_ps = ConnectionError("refusé")
    _appel()
    assert faux.types() == [("chat", 120)]


def test_rechargement_impossible_message_clair(faux):
    faux.pannes = [httpx.ReadTimeout("timed out")]
    with pytest.raises(llm.LLMUnavailableError, match="600 s"):
        _appel()


def test_ollama_demarre_apres_l_api(faux):
    faux.pannes = [ConnectionError("refusé"), ConnectionError("refusé")]
    warmup.start_warmup().join(ATTENTE_S)
    assert [kind for kind, _ in faux.types()][:4] == ["generate", "generate", "generate", "chat"]
    assert faux.charges == [MODELE]


def test_echec_definitif_journalise_api_debout_et_demandes_liberees(faux, caplog):
    faux.pannes = [ConnectionError("refusé")] * (warmup.MAX_ATTEMPTS + 1)
    with caplog.at_level(logging.WARNING), TestClient(app) as client:
        assert llm.wait_for_warmup(ATTENTE_S)
        assert client.get("/health").json()["api"] == "ok"
        reponse = client.post("/requests", json={"message": "Bonjour", "user_id": "sara"})
        detail = client.get(f"/requests/{reponse.json()['request_id']}").json()
    assert "Échauffement abandonné" in caplog.text
    assert detail["status"] == "failed" and "indisponible" in detail["answer"]


def test_delai_long_depasse_sans_nouvelle_tentative(faux):
    """Recommencer après 600 s ferait attendre les demandes près d'une heure."""
    faux.pannes = [httpx.ReadTimeout("timed out")]
    warmup.start_warmup().join(ATTENTE_S)
    assert faux.types() == [("generate", 600)]


def test_erreur_imprevue_libere_aussi_les_demandes(faux, monkeypatch):
    monkeypatch.setattr(warmup, "agent_prompts", lambda: 1 / 0)
    warmup.start_warmup().join(ATTENTE_S)
    assert not llm.is_warming_up()


def test_health_loading_pendant_le_rechargement_par_une_demande(faux, monkeypatch):
    """Modèle déchargé après 30 minutes : l'écran doit savoir qu'il se recharge."""
    from app.main import _llm_status

    vus, generer = [], faux._generate
    monkeypatch.setattr(faux, "_generate",
                        lambda *args: (vus.append(_llm_status()), generer(*args)))
    _appel()
    assert vus == ["loading"] and _llm_status() == "ok"
    faux.charges.clear()
    faux.pannes = [ConnectionError("refusé")]
    with pytest.raises(llm.LLMUnavailableError):
        _appel()
    assert _llm_status() == "ok", "un chargement en échec ne doit pas rester affiché"
