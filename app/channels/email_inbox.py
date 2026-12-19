"""Canal email : lecture périodique d'une boîte IMAP dédiée.

Désactivé tant que `IMAP_HOST`, `IMAP_USER` et `IMAP_PASSWORD` ne sont pas renseignés.
"""
from __future__ import annotations

import email
import imaplib
import logging
import re
import threading
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr
from typing import Callable

from app.config import get_settings
from app.db.requests import create_request
from app.graph import start_request

MAX_LENGTH = 4000
POLL_SECONDS = 60
QUOTE_MARKERS = (
    re.compile(r"^Le .{5,120} a écrit\s*:\s*$", re.IGNORECASE),
    re.compile(r"^On .{5,120} wrote\s*:\s*$", re.IGNORECASE),
    re.compile(r"^-{2,}\s*(Message d'origine|Original Message|Message transféré)", re.IGNORECASE),
    re.compile(r"^(De|From)\s*:\s.+@.+$", re.IGNORECASE),
)
SIGNATURE_MARKERS = (
    re.compile(r"^--\s*$"),
    re.compile(r"^(Cordialement|Bien cordialement|Bien à vous|Salutations|Regards|Best regards)\b",
               re.IGNORECASE),
    re.compile(r"^(Envoyé depuis|Sent from)\b", re.IGNORECASE),
)

_logger = logging.getLogger("agent.email_inbox")
Submit = Callable[[str, str], str]
ImapFactory = Callable[[str], imaplib.IMAP4]


@dataclass(frozen=True)
class InboundEmail:
    """Email entrant réduit à ce qui sert à l'agent."""

    sender: str
    subject: str
    body: str


def clean_email_body(text: str) -> str:
    """Retire messages cités et signature, puis limite à 4 000 caractères."""
    kept: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if any(marker.match(stripped) for marker in QUOTE_MARKERS + SIGNATURE_MARKERS):
            break
        if not stripped.startswith(">"):
            kept.append(line.rstrip())
    return "\n".join(kept).strip()[:MAX_LENGTH]


def _text_body(message: Message) -> str:
    """Première partie `text/plain` du message, décodée."""
    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        if part.get_content_type() == "text/plain":
            payload = part.get_payload(decode=True) or b""
            return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return ""


def parse_email(raw: bytes) -> InboundEmail:
    """Extrait expéditeur, objet et corps nettoyé d'un message brut."""
    message = email.message_from_bytes(raw)
    subject = str(make_header(decode_header(message.get("Subject", ""))))
    return InboundEmail(sender=parseaddr(message.get("From", ""))[1] or "inconnu",
                        subject=subject.strip(), body=clean_email_body(_text_body(message)))


def fetch_unseen(factory: ImapFactory = imaplib.IMAP4_SSL) -> list[InboundEmail]:
    """Lit les messages non lus de la boîte de réception (ils passent à « lu »)."""
    settings = get_settings()
    box = factory(settings.imap_host)
    try:
        box.login(settings.imap_user, settings.imap_password)
        box.select("INBOX")
        _, data = box.search(None, "UNSEEN")
        messages = []
        for number in data[0].split():
            _, parts = box.fetch(number, "(RFC822)")
            messages.append(parse_email(parts[0][1]))
        return messages
    finally:
        box.logout()


def to_request_text(message: InboundEmail) -> str:
    """Texte transmis à l'agent : objet et corps, limité à 4 000 caractères."""
    text = f"{message.subject}\n\n{message.body}" if message.subject else message.body
    return text.strip()[:MAX_LENGTH]


def submit_email(text: str, sender: str) -> str:
    """Crée la demande du canal email et exécute le graphe."""
    request_id = create_request(text, "email", sender)
    start_request(request_id)
    return request_id


def poll_once(factory: ImapFactory = imaplib.IMAP4_SSL, submit: Submit = submit_email) -> list[str]:
    """Transforme chaque email non lu en demande ; renvoie les identifiants créés."""
    if not get_settings().imap_enabled:
        return []
    created = []
    for message in fetch_unseen(factory):
        text = to_request_text(message)
        if text:
            created.append(submit(text, message.sender))
    return created


def _loop(stop: threading.Event) -> None:
    """Relève la boîte toutes les 60 secondes jusqu'au signal d'arrêt."""
    while not stop.is_set():
        try:
            poll_once()
        except Exception:  # noqa: BLE001 - une panne IMAP ne doit pas arrêter la relève
            _logger.exception("Échec de la relève IMAP")
        stop.wait(POLL_SECONDS)


def start_polling() -> threading.Event | None:
    """Démarre la relève périodique ; ne fait rien si IMAP n'est pas configuré."""
    if not get_settings().imap_enabled:
        _logger.info("Canal email désactivé : variables IMAP vides")
        return None
    stop = threading.Event()
    threading.Thread(target=_loop, args=(stop,), name="imap-poller", daemon=True).start()
    return stop
