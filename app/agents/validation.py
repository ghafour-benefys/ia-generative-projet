"""Validation des valeurs extraites par le routeur, avant le contrôle des champs obligatoires.

Deux règles générales : une valeur « vide » (`null`, `n/a`, `inconnu`…) n'est pas une valeur,
et une adresse email doit avoir la forme d'une adresse.

Destinataire d'un email sans adresse : le code cherche le contact dans le CRM, d'après le nom
donné par le routeur puis d'après les noms cités dans la demande. Une seule correspondance :
son adresse est utilisée et le choix est journalisé (`contact_resolved`). Aucune ou plusieurs :
le champ reste manquant et l'application pose la question. Jamais de supposition.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.grounding import fold, mentions, plain
from app.db.audit import log_event
from app.db.models import Contact
from app.schemas import Entities, Intent, IntentType, compute_missing_fields
from app.tools.reports import REPORT_TYPES

PLACEHOLDERS = frozenset({"null", "none", "n/a", "unknown", "inconnu"})
EMAIL_FORMAT = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
EMPTY_VALUE = "valeur vide"
BAD_EMAIL = "format d'adresse invalide"
BAD_REPORT_TYPE = "type de rapport hors liste"
EMAIL_INTENTS = (IntentType.PREPARE_EMAIL, IntentType.SEND_EMAIL)
MIN_NAME_LENGTH = 3


def is_placeholder(value: object) -> bool:
    """Vrai pour un texte vide ou un mot qui signifie « pas de valeur »."""
    return isinstance(value, str) and (not value.strip() or fold(value) in PLACEHOLDERS)


def is_email(value: str) -> bool:
    """Vrai si le texte a la forme d'une adresse email."""
    return EMAIL_FORMAT.fullmatch(value.strip()) is not None


def _names(contact: Contact) -> set[str]:
    """Façons de désigner un contact : nom complet, prénom, nom, société et son premier mot."""
    name, company = plain(contact.name), plain(contact.company or "")
    names = {name, company, *name.split(), *company.split()[:1]}
    return {value for value in names if len(value) >= MIN_NAME_LENGTH}


def _reachable(db: Session) -> list[Contact]:
    """Contacts qui ont une adresse email."""
    return [contact for contact in db.scalars(select(Contact).order_by(Contact.id)) if contact.email]


def matching_contacts(name: str, db: Session) -> list[Contact]:
    """Contacts désignés exactement par ce nom, ce prénom ou cette société."""
    wanted = fold(name)
    return [contact for contact in _reachable(db) if wanted in _names(contact)]


def mentioned_contacts(text: str, db: Session) -> list[Contact]:
    """Contacts dont le nom, le prénom ou la société est cité dans le texte de l'utilisateur."""
    return [contact for contact in _reachable(db)
            if any(mentions(text, name) for name in _names(contact))]


def _only(contacts: list[Contact]) -> Contact | None:
    """Le contact s'il est seul dans la liste, sinon rien."""
    return contacts[0] if len(contacts) == 1 else None


def _log_contact(db: Session, request_id: str | None, contact: Contact, source: str) -> None:
    """Consigne au journal le contact retenu comme destinataire."""
    log_event(db, request_id, "router", "contact_resolved",
              {"contact_id": contact.id, "name": contact.name, "company": contact.company,
               "email": contact.email, "source": source})


def resolve_recipient(intent: Intent, text: str, db: Session,
                      request_id: str | None = None) -> Intent:
    """Email sans adresse : prend celle du seul contact désigné, sinon laisse le champ manquant."""
    entities = intent.entities
    if intent.intent not in EMAIL_INTENTS or entities.recipient_email:
        return intent
    contact = _only(matching_contacts(entities.customer, db)) if entities.customer else None
    source = "customer" if contact else "demande"
    contact = contact or _only(mentioned_contacts(text, db))
    if contact is None:
        return intent
    _log_contact(db, request_id, contact, source)
    entities = entities.model_copy(update={"recipient_email": contact.email})
    return intent.model_copy(update={"entities": entities, "missing_fields":
                                     compute_missing_fields(intent.intent, entities)})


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
    contact = _only(matching_contacts(value, db))
    _reject(db, request_id, "recipient_email", value, BAD_EMAIL, contact.email if contact else None)
    if contact is not None:
        _log_contact(db, request_id, contact, "recipient_email")
    return {"recipient_email": contact.email if contact else None}


def _fix_report_type(value: str | None, db: Session, request_id: str | None) -> dict:
    """Ramène le type de rapport à la liste fermée du code, ou l'efface s'il n'en fait pas partie."""
    if not value:
        return {}
    known = next((kind for kind in REPORT_TYPES if plain(value) == kind), None)
    if known is None:
        _reject(db, request_id, "report_type", value, BAD_REPORT_TYPE)
    return {} if known == value else {"report_type": known}


def validate_intent(intent: Intent, db: Session, request_id: str | None = None) -> Intent:
    """Efface les valeurs invalides, recalcule les manques et journalise chaque rejet."""
    updates = _clear_placeholders(intent.entities, db, request_id)
    recipient = updates.get("recipient_email", intent.entities.recipient_email)
    updates.update(_fix_recipient(recipient, db, request_id))
    report_type = updates.get("report_type", intent.entities.report_type)
    updates.update(_fix_report_type(report_type, db, request_id))
    if not updates:
        return intent
    entities = intent.entities.model_copy(update=updates)
    return intent.model_copy(update={"entities": entities, "missing_fields":
                                     compute_missing_fields(intent.intent, entities)})
