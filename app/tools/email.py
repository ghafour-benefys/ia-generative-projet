"""Outils email : brouillon local, puis envoi simulé ou par SMTP selon `EMAIL_CONNECTOR`."""
from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.connectors import registry
from app.db.models import EmailDraft, utcnow
from app.placeholders import find_placeholders
from app.schemas import Risk
from app.tools.base import Tool, ToolExecutionError, UncertainOutcomeError, register


class EmailDraftArgs(BaseModel):
    """Arguments de `email.draft`."""

    to: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)


class EmailSendArgs(BaseModel):
    """Arguments de `email.send`."""

    draft_id: int


def unfilled_fields(subject: object, body: object) -> list[str]:
    """Champs à compléter de l'objet et du corps, sans doublon."""
    return list(dict.fromkeys(find_placeholders(f"{subject or ''}\n{body or ''}")))


def unfilled_note(result: dict) -> str:
    """Rappel ajouté à la confirmation d'un brouillon incomplet ; vide s'il est complet."""
    fields = ", ".join(result.get("unfilled") or [])
    return f" À compléter avant envoi : {fields}." if fields else ""


def draft_email(args: EmailDraftArgs, db: Session) -> dict:
    """Enregistre un brouillon."""
    draft = EmailDraft(to_address=args.to, subject=args.subject, body=args.body,
                       request_id=db.info.get("request_id"))
    db.add(draft)
    db.flush()
    result = {"draft_id": draft.id, "to": draft.to_address, "subject": draft.subject,
              "status": draft.status}
    unfilled = unfilled_fields(draft.subject, draft.body)
    return {**result, "unfilled": unfilled} if unfilled else result


def _mark_uncertain(draft_id: int, message_id: str, db: Session) -> None:
    """Bloque un nouvel envoi d'un brouillon dont l'envoi n'a pas été confirmé."""
    draft = db.get(EmailDraft, draft_id)
    draft.status, draft.external_id = "envoi_incertain", message_id


def _deliver(draft: EmailDraft) -> str | None:
    """Envoie réellement le brouillon si un connecteur est actif ; renvoie l'identifiant du message."""
    mailer = registry.email_client()
    if mailer is None:
        return None
    draft_id, message_id = draft.id, mailer.new_id()
    try:
        mailer.send(message_id, draft.to_address, draft.subject, draft.body)
    except UncertainOutcomeError as exc:
        exc.after_failure = lambda db: _mark_uncertain(draft_id, message_id, db)
        raise
    return message_id


def send_email(args: EmailSendArgs, db: Session) -> dict:
    """Envoie le brouillon (simulé ou réel) et le marque comme envoyé."""
    draft = db.get(EmailDraft, args.draft_id, with_for_update=True)
    if draft is None:
        raise ToolExecutionError(f"Brouillon {args.draft_id} introuvable")
    if draft.status == "envoye":
        raise ToolExecutionError(f"Brouillon {args.draft_id} déjà envoyé")
    if draft.status == "envoi_incertain":
        raise ToolExecutionError(f"Brouillon {args.draft_id} : un envoi non confirmé a déjà eu lieu, "
                                 "vérifier la boîte d'envoi")
    unfilled = unfilled_fields(draft.subject, draft.body)
    if unfilled:
        raise ToolExecutionError(f"Email non envoyé, champ à compléter : {', '.join(unfilled)}")
    external_id = _deliver(draft)
    draft.status, draft.external_id = "envoye", external_id
    draft.sent_at = utcnow()
    db.flush()
    result = {"draft_id": draft.id, "to": draft.to_address, "status": draft.status,
              "sent_at": draft.sent_at.isoformat()}
    return {**result, "external_id": external_id} if external_id else result


register(Tool(name="email.draft", description="Enregistre un brouillon d'email (to, subject, body).",
              args_schema=EmailDraftArgs, risk=Risk.MEDIUM, handler=draft_email))
register(Tool(name="email.send", description="Envoie un brouillon existant (draft_id).",
              args_schema=EmailSendArgs, risk=Risk.HIGH, handler=send_email))
