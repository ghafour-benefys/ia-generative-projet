"""Validation des valeurs extraites par le routeur, avant le contrôle des champs obligatoires.

Deux règles générales : une valeur « vide » (`null`, `n/a`, `inconnu`…) n'est pas une valeur,
et une adresse email doit avoir la forme d'une adresse. Un prénom mis à la place d'une adresse
est remplacé par l'adresse du contact s'il n'en désigne qu'un seul.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.grounding import fold
from app.db.audit import log_event
from app.db.models import Contact
from app.schemas import Entities, Intent, compute_missing_fields

PLACEHOLDERS = frozenset({"null", "none", "n/a", "unknown", "inconnu"})
EMAIL_FORMAT = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
EMPTY_VALUE = "valeur vide"
BAD_EMAIL = "format d'adresse invalide"


def is_placeholder(value: object) -> bool:
    """Vrai pour un texte vide ou un mot qui signifie « pas de valeur »."""
    return isinstance(value, str) and (not value.strip() or fold(value) in PLACEHOLDERS)


def is_email(value: str) -> bool:
    """Vrai si le texte a la forme d'une adresse email."""
    return EMAIL_FORMAT.fullmatch(value.strip()) is not None


def contact_email(name: str, db: Session) -> str | None:
    """Adresse du contact désigné par ce nom ou ce prénom, s'il est le seul à le porter."""
    wanted = fold(name)
    matches = [contact for contact in db.scalars(select(Contact))
               if contact.email and wanted in (fold(contact.name), *fold(contact.name).split())]
    return matches[0].email if len(matches) == 1 else None


def _reject(db: Session, request_id: str | None, field: str, value: object, reason: str,
            resolved_to: str | None = None) -> None:
    """Consigne au journal une valeur refusée."""
    payload = {"field": field, "value": value, "reason": reason}
    if resolved_to:
        payload["resolved_to"] = resolved_to
    log_event(db, request_id, "router", "invalid_value_rejected", payload)


def _clear_placeholders(entities: Entities, db: Session, request_id: str | None) -> dict:
    """Champs à effacer parce qu'ils contiennent une valeur vide."""
    updates: dict = {}
    for name in Entities.model_fields:
        if is_placeholder(getattr(entities, name)):
            updates[name] = None
            _reject(db, request_id, name, getattr(entities, name), EMPTY_VALUE)
    kept = {key: value for key, value in entities.fields_to_update.items()
            if not is_placeholder(value)}
    for key in entities.fields_to_update.keys() - kept.keys():
        _reject(db, request_id, f"fields_to_update.{key}", entities.fields_to_update[key], EMPTY_VALUE)
    if len(kept) != len(entities.fields_to_update):
        updates["fields_to_update"] = kept
    return updates


def _fix_recipient(value: str | None, db: Session, request_id: str | None) -> dict:
    """Remplace ou efface un destinataire qui n'a pas la forme d'une adresse."""
    if not value or is_email(value):
        return {}
    resolved = contact_email(value, db)
    _reject(db, request_id, "recipient_email", value, BAD_EMAIL, resolved)
    return {"recipient_email": resolved}


def validate_intent(intent: Intent, db: Session, request_id: str | None = None) -> Intent:
    """Efface les valeurs invalides, recalcule les manques et journalise chaque rejet."""
    updates = _clear_placeholders(intent.entities, db, request_id)
    recipient = updates.get("recipient_email", intent.entities.recipient_email)
    updates.update(_fix_recipient(recipient, db, request_id))
    if not updates:
        return intent
    entities = intent.entities.model_copy(update=updates)
    return intent.model_copy(update={"entities": entities, "missing_fields":
                                     compute_missing_fields(intent.intent, entities)})
