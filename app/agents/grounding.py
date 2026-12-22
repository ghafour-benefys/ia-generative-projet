"""Rejet des valeurs inventées par le LLM : adresse, identifiant, nom de client.

Une valeur est acceptée si elle figure dans ce que l'utilisateur a écrit ou si elle
correspond à un contact de la base. Sinon elle est effacée et consignée au journal.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.audit import log_event
from app.db.models import Contact
from app.schemas import Intent, Plan, compute_missing_fields
from app.tools.crm import query_value

CHECKED_ENTITIES = ("recipient_email", "record_id", "customer")
CHECKED_ARGS = {"to": "recipient_email", "record_id": "record_id", "customer": "customer"}
CUSTOMER_QUERY_TOOL = "crm.search"


def fold(text: object) -> str:
    """Minuscules sans accents, pour comparer des noms."""
    decomposed = unicodedata.normalize("NFD", str(text).lower())
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").strip()


def plain(text: object) -> str:
    """Minuscules sans accents ni ponctuation, espaces simples : pour comparer des valeurs."""
    return " ".join(re.sub(r"[^\w]+", " ", fold(text).replace("_", " ")).split())


def mentions(text: object, value: object) -> bool:
    """Vrai si la valeur figure dans le texte en mots entiers, à la normalisation près."""
    wanted = plain(value)
    return bool(wanted) and f" {wanted} " in f" {plain(text)} "


def user_text(raw_message: str, history: list[dict]) -> str:
    """Tout ce que l'utilisateur a écrit : la demande et ses réponses aux questions."""
    replies = [entry["content"] for entry in history if entry["role"] == "user"]
    return "\n".join([raw_message, *replies])


def _contacts(db: Session) -> list[Contact]:
    """Contacts de la base (jeu réduit : lecture complète)."""
    return list(db.scalars(select(Contact)))


def email_is_grounded(value: str, text: str, db: Session) -> bool:
    """Adresse écrite par l'utilisateur ou adresse d'un contact."""
    address = value.strip().lower()
    if address and address in text.lower():
        return True
    return db.scalar(select(Contact.id).where(func.lower(Contact.email) == address).limit(1)) is not None


def customer_is_grounded(value: str, text: str, db: Session) -> bool:
    """Nom écrit par l'utilisateur, ou nom ou société d'un contact.

    La valeur comparée est celle qui est cherchée : « societe:Nova » vaut « Nova ».
    """
    name = plain(query_value(value))
    if not name:
        return False
    if mentions(text, name):
        return True
    return any(name in (plain(contact.name), plain(contact.company or "")) for contact in _contacts(db))


def record_id_is_grounded(value: object, text: str, db: Session) -> bool:
    """Identifiant écrit par l'utilisateur, ou celui d'un contact que l'utilisateur a nommé."""
    identifier = str(value).strip()
    if identifier and re.search(rf"(?<![\w.]){re.escape(identifier)}(?![\w])", text):
        return True
    if not identifier.isdigit():
        return False
    contact = db.get(Contact, int(identifier))
    folded = fold(text)
    return contact is not None and any(
        name and fold(name) in folded for name in (contact.name, contact.company, contact.email))


CHECKS = {"recipient_email": email_is_grounded, "customer": customer_is_grounded,
          "record_id": record_id_is_grounded}


def ground_intent(intent: Intent, text: str, db: Session,
                  request_id: str | None = None) -> Intent:
    """Efface les entités inventées, recalcule les manques et journalise chaque rejet."""
    cleared: dict[str, None] = {}
    for name in CHECKED_ENTITIES:
        value = getattr(intent.entities, name)
        if value and not CHECKS[name](value, text, db):
            cleared[name] = None
            log_event(db, request_id, "router", "invented_value_rejected",
                      {"field": name, "value": value, "source": "intent"})
    if not cleared:
        return intent
    entities = intent.entities.model_copy(update=cleared)
    return intent.model_copy(update={"entities": entities, "missing_fields":
                                     compute_missing_fields(intent.intent, entities)})


def _plan_values(plan: Plan) -> list[tuple[int, str, str, object]]:
    """Valeurs du plan à contrôler : (étape, argument, règle, valeur)."""
    values = []
    for step in plan.steps:
        for arg, rule in CHECKED_ARGS.items():
            if arg in step.args:
                values.append((step.id, arg, rule, step.args[arg]))
        if step.tool == CUSTOMER_QUERY_TOOL and step.args.get("query"):
            values.append((step.id, "query", "customer", step.args["query"]))
    return values


def plan_grounding_error(plan: Plan, text: str, db: Session,
                         request_id: str | None = None) -> str | None:
    """Renvoie une anomalie si un argument du plan contient une valeur inventée."""
    problems = []
    for step_id, arg, rule, value in _plan_values(plan):
        if isinstance(value, str) and value.startswith("$"):
            continue  # référence au résultat d'une autre étape : valeur issue du système
        if value in (None, "") or CHECKS[rule](str(value), text, db):
            continue
        log_event(db, request_id, "planner", "invented_value_rejected",
                  {"field": arg, "value": value, "source": "plan", "step_id": step_id})
        problems.append(f"étape {step_id} : la valeur « {value} » de `{arg}` ne figure ni dans la "
                        "demande ni dans la base")
    return " ; ".join(problems) or None
