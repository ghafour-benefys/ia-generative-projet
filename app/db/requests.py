"""Lecture et mise à jour de la table `requests`."""
from __future__ import annotations

import uuid

from app.db.models import Request
from app.db.session import session_scope


def create_request(message: str, channel: str, user_id: str) -> str:
    """Enregistre une demande reçue et renvoie son identifiant."""
    request_id = str(uuid.uuid4())
    with session_scope() as db:
        db.add(Request(id=request_id, channel=channel, user_id=user_id,
                       raw_message=message, status="received"))
    return request_id


def update_request(request_id: str, **fields: object) -> None:
    """Met à jour les colonnes données (statut, intention, plan, réponse)."""
    with session_scope() as db:
        row = db.get(Request, request_id)
        if row is None:
            return
        for name, value in fields.items():
            setattr(row, name, value)
