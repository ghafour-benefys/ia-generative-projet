"""Envoi SMTP : seulement après approbation, une seule fois, avec l'identifiant du message conservé."""
from __future__ import annotations

import smtplib

import pytest

import app.tools  # noqa: F401
from app.db.models import EmailDraft
from app.tools.base import (ApprovalRequiredError, ToolExecutionError, UncertainOutcomeError, execute)
from tests.tools.helpers import approve, make_request
from tests.tools.service_helpers import SECRETS, SMTP_ENV, FakeSmtp, use

DRAFT = {"to": "karim@exemple.com", "subject": "Réunion", "body": "Bonjour, à jeudi."}


@pytest.fixture
def server(monkeypatch):
    fake = FakeSmtp()
    use(monkeypatch, SMTP_ENV)
    monkeypatch.setattr(smtplib, "SMTP", fake)
    monkeypatch.setattr(smtplib, "SMTP_SSL", fake)
    return fake


@pytest.fixture
def draft_id(db, server):
    make_request(db)
    return execute("email.draft", DRAFT, db, request_id="req-1", step_id=1)["draft_id"]


def send(db, draft_id, step_id=2):
    """Envoi approuvé."""
    approve(db, "req-1", step_id, "email.send", {"draft_id": draft_id})
    return execute("email.send", {"draft_id": draft_id}, db, request_id="req-1", step_id=step_id)


def test_brouillon_reste_local(server, draft_id):
    assert server.steps == []


def test_envoi_approuve_garde_l_identifiant_du_message(db, server, draft_id):
    result = send(db, draft_id)
    message, draft = server.sent[0], db.get(EmailDraft, draft_id)
    assert (message["To"], message["Subject"], message["From"]) == (DRAFT["to"], "Réunion", "agent@exemple.com")
    assert draft.external_id == result["external_id"] == message["Message-ID"]
    assert draft.status == "envoye" and server.timeout == 8
    assert server.steps == ["connect", "starttls", "login", "send", "quit"]


def test_envoi_simule_sans_identifiant(db, monkeypatch, server, draft_id):
    monkeypatch.setenv("EMAIL_CONNECTOR", "simulated")
    assert set(send(db, draft_id)) == {"draft_id", "to", "status", "sent_at"}
    assert server.steps == []


@pytest.mark.parametrize("approved", [None, {"draft_id": 999}])
def test_sans_approbation_valide_aucune_connexion(db, server, draft_id, approved):
    if approved:
        approve(db, "req-1", 2, "email.send", approved)
    with pytest.raises(ApprovalRequiredError):
        execute("email.send", {"draft_id": draft_id}, db, request_id="req-1", step_id=2)
    assert server.steps == []


@pytest.mark.parametrize("step, failure, message", [
    ("login", smtplib.SMTPAuthenticationError(535, SECRETS[3].encode()), "identifiants refusés"),
    ("connect", TimeoutError(), "connexion impossible"),
    ("starttls", smtplib.SMTPNotSupportedError(), "connexion impossible"),
    ("send", smtplib.SMTPRecipientsRefused({}), "refusé par le serveur")])
def test_echec_certain_le_brouillon_reste_envoyable(db, server, draft_id, step, failure, message):
    server.failures[step] = failure
    with pytest.raises(ToolExecutionError, match=message) as error:
        send(db, draft_id)
    assert not isinstance(error.value, UncertainOutcomeError) and SECRETS[3] not in str(error.value)
    assert db.get(EmailDraft, draft_id).status == "brouillon"
    server.failures.clear()
    assert send(db, draft_id, step_id=3)["status"] == "envoye"


@pytest.mark.parametrize("failure", [TimeoutError(), smtplib.SMTPServerDisconnected("coupé")])
def test_coupure_pendant_l_envoi_bloque_un_second_envoi(db, server, draft_id, failure):
    server.failures["send"] = failure
    with pytest.raises(UncertainOutcomeError, match="résultat inconnu"):
        send(db, draft_id)
    draft = db.get(EmailDraft, draft_id)
    assert draft.status == "envoi_incertain" and draft.external_id
    server.failures.clear()
    with pytest.raises(ToolExecutionError, match="non confirmé"):
        send(db, draft_id, step_id=3)
    assert server.steps.count("send") == 1


def test_erreur_apres_acceptation_n_est_pas_un_echec(db, server, draft_id):
    server.failures["quit"] = smtplib.SMTPServerDisconnected("coupé")
    assert send(db, draft_id)["status"] == "envoye"


def test_deja_envoye_refuse(db, server, draft_id):
    send(db, draft_id)
    with pytest.raises(ToolExecutionError, match="déjà envoyé"):
        send(db, draft_id, step_id=3)
    assert len(server.sent) == 1


@pytest.mark.parametrize("field, value", [("to_address", "a@exemple.com,b@autre.com"),
                                          ("subject", "Bonjour\nBcc: b@autre.com")])
def test_second_destinataire_ou_en_tete_injecte_refuse(db, server, draft_id, field, value):
    setattr(db.get(EmailDraft, draft_id), field, value)
    db.flush()
    with pytest.raises(ToolExecutionError):
        send(db, draft_id)
    assert server.steps == []
