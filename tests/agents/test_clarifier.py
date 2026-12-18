"""Tests de l'agent clarificateur avec le LLM simulé."""
from app import llm
from app.agents.clarifier import ask_question, fallback_question
from app.fake_llm import FakeLLM
from app.schemas import Entities, Intent


def _intent(missing):
    return Intent(intent="generer_rapport", confidence=0.9, entities=Entities(report_type="ventes"),
                  missing_fields=missing, reasoning="test")


def test_question_fixe_du_llm():
    llm.set_llm(FakeLLM([{"question": "Sur quelle période ?"}]))
    assert ask_question("Rapport des ventes", [], _intent(["period_start"])) == "Sur quelle période ?"


def test_contexte_et_demande_balises():
    fake = FakeLLM([{"question": "?"}])
    llm.set_llm(fake)
    ask_question("Rapport des ventes", [], _intent(["period_start", "period_end"]))
    user = fake.calls[0][1]["content"]
    assert '"missing_fields": ["period_start", "period_end"]' in user
    assert "<demande>Rapport des ventes</demande>" in user


def test_regle_simulee_cite_les_champs():
    question = ask_question("Rapport des ventes", [], _intent(["period_start"]))
    assert "period_start" in question


def test_demande_incomprise_demande_une_reformulation():
    assert "reformuler" in ask_question("???", [], None)


def test_repli_deterministe_si_llm_invalide():
    llm.set_llm(FakeLLM(["{", "{", "{"]))
    question = ask_question("Rapport des ventes", [], _intent(["period_start", "period_end"]))
    assert question == fallback_question(_intent(["period_start", "period_end"]))
    assert "date de début" in question
