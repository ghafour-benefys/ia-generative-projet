"""Avis Slack : une validation est attendue, puis son résultat.

Le message ne contient que le type d'action et un numéro court : ni le texte de la demande, ni un nom,
ni une adresse. Une panne de Slack est notée au journal et ne change rien à la demande.
"""
from __future__ import annotations

from sqlalchemy import select

from app.connectors import registry
from app.db.audit import log_event
from app.db.models import Approval, Request
from app.db.session import session_scope
from app.errors import ToolError
from app.tools.base import VALID_APPROVAL_STATUSES

ACTIONS = {"email.send": "envoyer un email", "email.draft": "enregistrer un brouillon d'email",
           "crm.update": "modifier un contact", "crm.delete": "supprimer un contact",
           "tasks.update": "modifier une tâche", "tasks.delete": "supprimer une tâche"}
OUTCOMES = {"done": "terminée", "rejected": "refusée", "failed": "en échec"}


def _message(request_id: str) -> str | None:
    """Texte à publier selon l'état de la demande ; `None` si elle n'a demandé aucune validation."""
    with session_scope() as db:
        request = db.get(Request, request_id)
        approvals = db.scalars(select(Approval).where(Approval.request_id == request_id)
                               .order_by(Approval.id)).all()
        if request is None or not approvals:
            return None
        number = request_id[:8]
        if request.status == "awaiting_approval":
            actions = ", ".join(ACTIONS.get(item.tool, item.tool) for item in approvals
                                if item.status == "pending")
            return f"Validation attendue (demande {number}) : {actions}. À décider dans la page Validations."
        if request.status not in OUTCOMES:
            return None
        accepted = sum(item.status in VALID_APPROVAL_STATUSES for item in approvals)
        return (f"Demande {number} {OUTCOMES[request.status]}. Validations accordées : {accepted}, "
                f"refusées ou expirées : {len(approvals) - accepted}.")


def notify(request_id: str) -> None:
    """Publie l'avis correspondant à l'état atteint, si Slack est activé."""
    event, payload = "notification_sent", {"service": "slack"}
    try:
        channel = registry.notify_client()
        text = _message(request_id) if channel else None
        if text is None:
            return
        channel.post(text)
    except ToolError as exc:
        event, payload = "notification_failed", {"service": "slack", "error": str(exc)}
    with session_scope() as db:
        log_event(db, request_id, "system", event, payload)
