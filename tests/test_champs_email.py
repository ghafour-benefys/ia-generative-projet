"""Champs laissés vides par le modèle dans un email (« [Votre Nom] ») : retirés, refusés ou signalés."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.tools  # noqa: F401
from app import llm
from app.agents.workers.email_agent import email_agent_node
from app.db.models import AuditLog, EmailDraft
from app.db.session import session_scope
from app.fake_llm import FakeLLM
from app.main import app
from app.placeholders import find_placeholders, strip_signature
from app.schemas import Entities, Intent, Plan, Risk, Step
from app.tools.base import ToolExecutionError, execute
from tests.tools.helpers import approve, make_request

TO = "karim.haddad@exemple.com"
MESSAGE = f"Envoie un email à {TO} pour confirmer la réunion de jeudi"
PROPRE = "Bonjour,\n\nJe confirme la réunion.\n\nCordialement"
VALIDATEUR = {"X-User-Token": "jeton-validateur-test"}


# --- détection et retrait ---------------------------------------------------------------------

@pytest.mark.parametrize("text, found", [
    ("Bonjour [Nom du client],", ["[Nom du client]"]),
    ("le [date] à [heure]", ["[date]", "[heure]"]),
    ("Cordialement,\n[Votre Nom]", ["[Votre Nom]"]),
    ("[Insérer le lien] puis [Prénom]", ["[Insérer le lien]", "[Prénom]"]),
    ("[Your Name]", ["[Your Name]"]),
    ("[URGENT] Facture [2026-12] du [Projet Atlas], voir [1]", []),
    ("[Note] la [Datelist] et [Nominations] sont prêtes", []),
    ("Bonjour Karim", []),
])
def test_champs_detectes(text, found):
    assert find_placeholders(text) == found


@pytest.mark.parametrize("ending", [",\n[Votre Nom]", ",\n[Votre nom]", ",\n\n[Votre Nom]\n[Votre Poste]\n",
                                    ", [Votre Nom]", "\n[Prénom Nom]", "\n[Signature]"])
def test_signature_vide_retiree(ending):
    assert strip_signature(PROPRE + ending) == PROPRE


@pytest.mark.parametrize("text", [
    PROPRE, PROPRE + ",\nSara", "Bonjour [Nom du client],\n\nMerci.", "Rendez-vous le [date]",
    "Merci d'écrire à [Votre Nom]", "À livrer ici :\n[Votre adresse]", "[Votre Nom]"])
def test_le_reste_du_texte_n_est_jamais_modifie(text):
    assert strip_signature(text) == text


# --- demande complète -------------------------------------------------------------------------

@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _script(intent, *bodies, subject="Réunion"):
    """Réponses du modèle simulé : une intention, puis un plan par corps d'email."""
    plans = []
    for body in bodies:
        steps = [{"id": 1, "tool": "email.draft", "args": {"to": TO, "subject": subject, "body": body}}]
        if intent == "envoyer_email":
            steps.append({"id": 2, "tool": "email.send", "args": {"draft_id": "$1.draft_id"},
                          "depends_on": [1]})
        plans.append({"steps": steps, "summary": "s"})
    fake = FakeLLM([{"intent": intent, "confidence": 0.9, "missing_fields": [], "reasoning": "t",
                     "entities": {"recipient_email": TO, "description": "Confirmer la réunion"}}, *plans])
    llm.set_llm(fake)
    return fake


def _post(client):
    request_id = client.post("/requests", json={"message": MESSAGE}).json()["request_id"]
    return client.get(f"/requests/{request_id}").json()


def test_le_validateur_voit_l_email_sans_signature_vide(client):
    _script("envoyer_email", PROPRE + ",\n[Votre Nom]")
    view = _post(client)
    approval = client.get("/approvals").json()[0]
    assert approval["email"]["body"] == PROPRE
    assert any("[Votre Nom]" in notice["text"] for notice in view["display"]["notices"])
    assert client.post(f"/approvals/{approval['id']}/decision", json={"decision": "approve"},
                       headers=VALIDATEUR).status_code == 200
    with session_scope() as db:
        draft = db.scalars(select(EmailDraft)).one()
        assert (draft.status, draft.body) == ("envoye", PROPRE)
        event = db.scalars(select(AuditLog).where(AuditLog.event == "email_signature_removed")).one()
        assert event.payload == {"step_id": 1, "removed": ["[Votre Nom]"]}


def test_le_modele_corrige_un_champ_vide_avant_la_validation(client):
    fake = _script("envoyer_email", "Bonjour [Nom du client],\n\nMerci.", PROPRE)
    assert _post(client)["status"] == "awaiting_approval"
    assert client.get("/approvals").json()[0]["email"]["body"] == PROPRE
    assert "[Nom du client]" in json.dumps(fake.calls[2], ensure_ascii=False)


@pytest.mark.parametrize("subject, body", [("Réunion", "Bonjour [Nom du client],\n\nMerci."),
                                           ("Réunion du [date]", PROPRE)])
def test_un_envoi_encore_incomplet_n_arrive_pas_au_validateur(client, subject, body):
    _script("envoyer_email", body, body, subject=subject)
    view = _post(client)
    assert view["status"] == "failed" and "champ à compléter" in view["display"]["answer"]
    assert client.get("/approvals").json() == []


def test_un_brouillon_incomplet_est_enregistre_et_signale(client):
    fake = _script("preparer_email", "Bonjour [Nom du client],\n\nMerci.")
    view = _post(client)
    assert view["status"] == "done" and len(fake.calls) == 2
    for answer in (view["answer"], view["display"]["answer"]):
        assert "À compléter avant envoi : [Nom du client]" in answer


# --- agent email et outil d'envoi -------------------------------------------------------------

def test_signature_vide_retiree_quand_l_agent_email_redige(db):
    make_request(db, "req-1")
    db.commit()
    llm.set_llm(FakeLLM([{"subject": "Réunion", "body": PROPRE + ",\n[Votre Nom]"}]))
    step = Step(id=1, tool="email.draft", args={"to": TO}, risk=Risk.MEDIUM)
    intent = Intent(intent="preparer_email", confidence=0.9, reasoning="t", entities=Entities())
    email_agent_node({"request_id": "req-1", "channel": "chat", "user_id": "u", "raw_message": "x",
                      "history": [], "intent": intent, "plan": Plan(summary="s", steps=[step]),
                      "current_step": 1, "pending_approvals": [], "results": [], "error": None,
                      "final_answer": None})
    assert db.scalars(select(EmailDraft)).one().body == PROPRE
    assert db.scalars(select(AuditLog).where(AuditLog.event == "email_signature_removed")).one()


def test_l_outil_refuse_d_envoyer_un_email_incomplet_meme_approuve(db):
    request_id = make_request(db)
    draft = {"to": TO, "subject": "Réunion", "body": "Bonjour [Nom du client]"}
    draft_id = execute("email.draft", draft, db, request_id=request_id, step_id=1)["draft_id"]
    approve(db, request_id, 2, "email.send", {"draft_id": draft_id})
    with pytest.raises(ToolExecutionError, match="Nom du client"):
        execute("email.send", {"draft_id": draft_id}, db, request_id=request_id, step_id=2)
    assert db.get(EmailDraft, draft_id).status == "brouillon"
