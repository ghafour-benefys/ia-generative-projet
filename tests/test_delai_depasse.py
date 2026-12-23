"""Un appel au modèle qui dépasse le délai : message clair, demande « failed », jamais de blocage."""
import json

import httpx
from sqlalchemy import select

from app import llm
from app.db.models import EmailDraft, Task
from app.db.session import session_scope
from tests.graph_helpers import events, request_row, submit

INTENT_TACHE = {"intent": "creer_tache", "confidence": 0.9, "entities": {"title": "Relancer Atlas"}}
INTENT_EMAIL = {"intent": "preparer_email", "confidence": 0.9, "entities": {
    "recipient_email": "sara.benali@exemple.com", "description": "Confirmer la réunion"}}
PLAN_EMAIL = {"summary": "Brouillon", "steps": [
    {"id": 1, "tool": "email.draft", "args": {"to": "sara.benali@exemple.com"}}]}


class Lent:
    """Modèle qui répond aux premiers appels, puis ne répond plus dans le délai."""

    def __init__(self, *reponses: dict) -> None:
        self.reponses, self.appels = list(reponses), 0

    def chat(self, messages: list[dict], schema: dict) -> str:
        self.appels += 1
        if self.reponses:
            return json.dumps(self.reponses.pop(0))
        raise llm.LLMUnavailableError(llm.timeout_message())

    def is_available(self) -> bool:
        return True


def _count(model) -> int:
    with session_scope() as db:
        return len(db.scalars(select(model)).all())


def _executed(request_id: str) -> bool:
    return any(event == "tool_called" for _, event in events(request_id))


def test_delai_depasse_au_routeur_avec_le_client_reel(monkeypatch):
    """De bout en bout avec le vrai client : httpx signale le délai, la demande se clôt."""
    client, appels = llm.OllamaClient(), []

    def trop_long(**kwargs):
        appels.append(kwargs)
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(client._client, "chat", trop_long)
    llm.set_llm(client)
    row = request_row(request_id := submit("Crée une tâche : relancer Atlas"))
    assert row.status == "failed" and not _executed(request_id)
    assert "n'a pas abouti" in row.final_answer and "n'a pas répondu en 120 s" in row.final_answer
    assert len(appels) == 1, "le résumé d'un échec du modèle ne doit pas rappeler le modèle"


def test_delai_depasse_au_planificateur():
    modele = Lent(INTENT_TACHE)
    llm.set_llm(modele)
    row = request_row(request_id := submit("Crée une tâche : relancer Atlas"))
    assert row.status == "failed" and _count(Task) == 0 and not _executed(request_id)
    assert "Planification impossible" in row.final_answer and "délai dépassé" in row.final_answer
    assert modele.appels == 2, "routeur puis planificateur, pas d'appel de plus pour le résumé"


def test_delai_depasse_pendant_la_redaction_de_l_email():
    modele = Lent(INTENT_EMAIL, PLAN_EMAIL)
    llm.set_llm(modele)
    row = request_row(submit("Prépare un email pour sara.benali@exemple.com : confirmer la réunion"))
    assert row.status == "failed" and _count(EmailDraft) == 0
    assert "email.draft" in row.final_answer and "délai dépassé" in row.final_answer
    assert modele.appels == 3


class Bavard(Lent):
    """Modèle dont la génération ne s'arrête pas : le client la coupe au plafond de jetons."""

    def chat(self, messages: list[dict], schema: dict) -> str:
        self.appels += 1
        if self.reponses:
            return json.dumps(self.reponses.pop(0))
        raise llm.LLMOutputError(llm.truncated_message(schema))


def test_generation_sans_fin_au_planificateur():
    modele = Bavard(INTENT_TACHE)
    llm.set_llm(modele)
    row = request_row(request_id := submit("Crée une tâche : relancer Atlas"))
    assert row.status == "failed" and _count(Task) == 0 and not _executed(request_id)
    assert "Planification impossible" in row.final_answer
    assert "plafond de 500 jetons" in row.final_answer
    assert modele.appels == 2, "ni relance du planificateur, ni appel de plus pour le résumé"
