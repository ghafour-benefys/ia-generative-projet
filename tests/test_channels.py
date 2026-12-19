"""Canaux d'entrée : email IMAP (simulé) et particularités du webhook."""
from email.message import EmailMessage

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.channels import email_inbox
from app.channels.email_inbox import (clean_email_body, fetch_unseen, parse_email, poll_once,
                                      start_polling)
from app.db.models import EmailDraft, Request, Task
from app.db.session import init_db, session_scope
from app.main import app


def _raw(sender, subject, body):
    message = EmailMessage()
    message["From"], message["Subject"] = sender, subject
    message.set_content(body)
    return message.as_bytes()


class FakeImap:
    """Boîte IMAP simulée : aucun réseau."""

    messages: list[bytes] = []
    log: list[tuple] = []

    def __init__(self, host):
        FakeImap.log.append(("connect", host))

    def login(self, user, password):
        FakeImap.log.append(("login", user))

    def select(self, mailbox):
        return "OK", [b"1"]

    def search(self, charset, criterion):
        FakeImap.log.append(("search", criterion))
        return "OK", [" ".join(str(i + 1) for i in range(len(self.messages))).encode()]

    def fetch(self, number, spec):
        return "OK", [(b"1 (RFC822)", self.messages[int(number) - 1])]

    def logout(self):
        FakeImap.log.append(("logout",))


def _enable_imap(monkeypatch, *messages):
    monkeypatch.setenv("IMAP_HOST", "imap.exemple.test")
    monkeypatch.setenv("IMAP_USER", "agent")
    monkeypatch.setenv("IMAP_PASSWORD", "factice")
    FakeImap.messages, FakeImap.log = list(messages), []


def test_nettoyage_des_citations_et_de_la_signature():
    body = ("Bonjour,\nCrée une tâche : rappeler Atlas\n> ancien message cité\n\n"
            "Cordialement,\nSara\n\nLe lun. 2 mars 2026 à 10:00, Paul <p@x.fr> a écrit :\n> blabla")
    assert clean_email_body(body) == "Bonjour,\nCrée une tâche : rappeler Atlas"
    assert clean_email_body("Texte\n-- \nSignature") == "Texte"
    assert clean_email_body("Texte\nOn Mon, Mar 2, 2026 Paul <p@x.fr> wrote:\nold") == "Texte"
    assert len(clean_email_body("a" * 5000)) == 4000


def test_analyse_d_un_email_brut():
    parsed = parse_email(_raw("Sara Benali <sara.benali@exemple.com>", "Tâche à créer",
                              "Crée une tâche : rappeler Atlas\n-- \nSara"))
    assert (parsed.sender, parsed.subject, parsed.body) == (
        "sara.benali@exemple.com", "Tâche à créer", "Crée une tâche : rappeler Atlas")


def test_canal_desactive_si_variables_imap_vides():
    def interdit(host):
        raise AssertionError("aucune connexion IMAP ne doit être tentée")

    assert poll_once(factory=interdit) == []
    assert start_polling() is None


def test_releve_imap_simulee(monkeypatch):
    _enable_imap(monkeypatch, _raw("a@exemple.com", "Un", "Corps un"), _raw("b@exemple.com", "", "Corps deux"))
    messages = fetch_unseen(FakeImap)
    assert [(m.sender, m.body) for m in messages] == [("a@exemple.com", "Corps un"),
                                                      ("b@exemple.com", "Corps deux")]
    assert FakeImap.log == [("connect", "imap.exemple.test"), ("login", "agent"),
                            ("search", "UNSEEN"), ("logout",)]


def test_email_entrant_devient_une_demande_traitee(monkeypatch):
    init_db()
    _enable_imap(monkeypatch, _raw("Sara <sara.benali@exemple.com>", "Nouvelle tâche",
                                   "Crée une tâche : rappeler le client Atlas\n\nCordialement,\nSara"))
    created = poll_once(factory=FakeImap)
    assert len(created) == 1
    with session_scope() as db:
        row = db.get(Request, created[0])
        assert (row.channel, row.user_id, row.status) == ("email", "sara.benali@exemple.com", "done")
        assert "Cordialement" not in row.raw_message
        assert db.scalars(select(Task)).one().title == "Rappeler le client Atlas"


def test_email_incomplet_la_question_part_en_brouillon_de_reponse(monkeypatch):
    init_db()
    _enable_imap(monkeypatch, _raw("client@ailleurs.org", "", "Génère le rapport des ventes"))
    request_id = poll_once(factory=FakeImap)[0]
    with session_scope() as db:
        assert db.get(Request, request_id).status == "clarifying"
        draft = db.scalars(select(EmailDraft)).one()
        assert (draft.to_address, draft.status, draft.request_id) == (
            "client@ailleurs.org", "brouillon", request_id)
        assert "period_start" in draft.body


def test_demarrage_de_la_releve_si_imap_configure(monkeypatch):
    _enable_imap(monkeypatch)
    started = []
    monkeypatch.setattr(email_inbox.threading.Thread, "start", lambda self: started.append(self.name))
    stop = start_polling()
    assert stop is not None and started == ["imap-poller"]
    stop.set()


def test_webhook_incomplet_attend_dans_l_interface_sans_brouillon():
    with TestClient(app) as client:
        response = client.post("/webhooks/inbound", json={"message": "Génère le rapport des ventes"},
                               headers={"X-Webhook-Token": "jeton-test"})
        request_id = response.json()["request_id"]
        detail = client.get(f"/requests/{request_id}").json()
        assert detail["status"] == "clarifying" and detail["question"]
        reply = client.post(f"/requests/{request_id}/reply", json={"message": "novembre 2026"})
        assert reply.status_code == 202
        assert client.get(f"/requests/{request_id}").json()["status"] == "done"
    with session_scope() as db:
        assert db.scalars(select(EmailDraft)).all() == []
