"""Tests de l'appel structuré avec relance."""
import httpx
import pytest

from app import llm
from app.fake_llm import FakeLLM
from app.llm import LLMOutputError, call_structured
from app.schemas import Intent

VALIDE = {"intent": "creer_tache", "confidence": 0.9, "reasoning": "ok",
          "entities": {"title": "Appeler Atlas"}}


def test_reponse_valide_au_premier_essai():
    fake = FakeLLM([VALIDE])
    result = call_structured("sys", "<demande>x</demande>", Intent, client=fake)
    assert isinstance(result, Intent) and result.entities.title == "Appeler Atlas"
    assert len(fake.calls) == 1


def test_schema_json_et_messages_transmis():
    seen = {}

    class Spy(FakeLLM):
        def chat(self, messages, schema):
            seen["schema"] = schema
            return super().chat(messages, schema)

    call_structured("système", "utilisateur", Intent, client=Spy([VALIDE]))
    assert seen["schema"]["title"] == "Intent"


def test_json_invalide_puis_valide_relance_avec_erreur():
    fake = FakeLLM(["pas du json", VALIDE])
    result = call_structured("sys", "user", Intent, client=fake)
    assert result.intent.value == "creer_tache"
    relance = fake.calls[1]
    assert relance[-2] == {"role": "assistant", "content": "pas du json"}
    assert "invalide" in relance[-1]["content"]


def test_deux_relances_invalides_puis_valide():
    fake = FakeLLM(["{", '{"intent": "x"}', VALIDE])
    assert call_structured("sys", "user", Intent, client=fake).confidence == 0.9
    assert len(fake.calls) == 3


def test_json_invalide_deux_relances_puis_llm_output_error():
    fake = FakeLLM(["{", "toujours faux", '{"intent": "inconnue"}'])
    with pytest.raises(LLMOutputError):
        call_structured("sys", "user", Intent, client=fake)
    assert len(fake.calls) == 3


def test_max_retries_deux_echecs_puis_erreur():
    fake = FakeLLM(["{", "{"])
    with pytest.raises(LLMOutputError):
        call_structured("sys", "user", Intent, max_retries=1, client=fake)
    assert len(fake.calls) == 2


def test_evenements_journalises():
    events = []
    fake = FakeLLM(["{", VALIDE])
    call_structured("sys", "user", Intent, client=fake,
                    logger=lambda event, payload, ms: events.append((event, payload["attempt"])))
    assert events == [("llm_retry", 1), ("llm_call", 2)]


def test_backend_fake_choisi_par_variable():
    assert isinstance(llm.get_llm(), FakeLLM)


def test_backend_ollama_choisi_par_variable(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "ollama")
    assert isinstance(llm.get_llm(), llm.OllamaClient)


def test_backend_inconnu(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "gpt")
    with pytest.raises(ValueError):
        llm.get_llm()


def test_client_ollama_format_et_temperature(monkeypatch):
    """Le client réel transmet le schéma et la température 0 (sans réseau)."""
    monkeypatch.setenv("LLM_MODEL", "modele-test")
    client = llm.OllamaClient()
    seen = {}

    class Reponse:
        class message:  # noqa: N801
            content = "{}"

    def faux_chat(**kwargs):
        seen.update(kwargs)
        return Reponse()

    monkeypatch.setattr(client._client, "chat", faux_chat)
    assert client.chat([{"role": "user", "content": "x"}], {"type": "object"}) == "{}"
    assert seen["format"] == {"type": "object"} and seen["options"]["temperature"] == 0
    assert seen["model"] == "modele-test"


def test_client_ollama_panne_reseau(monkeypatch):
    client = llm.OllamaClient()

    def panne(**kwargs):
        raise ConnectionError("refusé")

    monkeypatch.setattr(client._client, "chat", panne)
    with pytest.raises(llm.LLMUnavailableError):
        client.chat([], {})


def test_client_ollama_delai_depasse(monkeypatch):
    """Un appel plus long que le délai devient « indisponible », pas une erreur non gérée."""
    client = llm.OllamaClient()

    def trop_long(**kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(client._client, "chat", trop_long)
    with pytest.raises(llm.LLMUnavailableError, match="délai"):
        client.chat([], {})


def _client_qui_repond(monkeypatch, done_reason):
    client, seen = llm.OllamaClient(), {}

    class Reponse:
        class message:  # noqa: N801
            content = '{"steps":[{"id":1'

    Reponse.done_reason = done_reason

    def faux_chat(**kwargs):
        seen.update(kwargs)
        return Reponse()

    monkeypatch.setattr(client._client, "chat", faux_chat)
    return client, seen


@pytest.mark.parametrize("schema, plafond", [("Intent", 300), ("Plan", 500), ("Inconnu", 600)])
def test_client_ollama_plafond_de_jetons_par_agent(monkeypatch, schema, plafond):
    client, seen = _client_qui_repond(monkeypatch, "stop")
    client.chat([], {"title": schema})
    assert seen["options"]["num_predict"] == plafond


def test_client_ollama_sortie_coupee_au_plafond_sans_relance(monkeypatch):
    """Une génération arrêtée par le plafond de jetons est un échec net, pas une sortie à relancer."""
    client, _ = _client_qui_repond(monkeypatch, "length")
    with pytest.raises(LLMOutputError, match="plafond de 500 jetons"):
        client.chat([], {"title": "Plan"})
