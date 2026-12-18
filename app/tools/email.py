"""Outils email : brouillon et envoi simulé (aucun message réel ne part)."""
from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import EmailDraft, utcnow
from app.schemas import Risk
from app.tools.base import Tool, ToolExecutionError, register


class EmailDraftArgs(BaseModel):
    """Arguments de `email.draft`."""

    to: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)


class EmailSendArgs(BaseModel):
    """Arguments de `email.send`."""

    draft_id: int


def draft_email(args: EmailDraftArgs, db: Session) -> dict:
    """Enregistre un brouillon."""
    draft = EmailDraft(to_address=args.to, subject=args.subject, body=args.body,
                       request_id=db.info.get("request_id"))
    db.add(draft)
    db.flush()
    return {"draft_id": draft.id, "to": draft.to_address, "subject": draft.subject,
            "status": draft.status}


def send_email(args: EmailSendArgs, db: Session) -> dict:
    """Marque le brouillon comme envoyé (envoi simulé)."""
    draft = db.get(EmailDraft, args.draft_id)
    if draft is None:
        raise ToolExecutionError(f"Brouillon {args.draft_id} introuvable")
    if draft.status == "envoye":
        raise ToolExecutionError(f"Brouillon {args.draft_id} déjà envoyé")
    draft.status = "envoye"
    draft.sent_at = utcnow()
    db.flush()
    return {"draft_id": draft.id, "to": draft.to_address, "status": draft.status,
            "sent_at": draft.sent_at.isoformat()}


register(Tool(name="email.draft", description="Enregistre un brouillon d'email (to, subject, body).",
              args_schema=EmailDraftArgs, risk=Risk.MEDIUM, handler=draft_email))
register(Tool(name="email.send", description="Envoie un brouillon existant (draft_id).",
              args_schema=EmailSendArgs, risk=Risk.HIGH, handler=send_email))
