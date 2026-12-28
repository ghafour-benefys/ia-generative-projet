"""Outils CRM (enregistrements de type « contact ») : base simulée, ou HubSpot selon `CRM_CONNECTOR`."""
from __future__ import annotations

import re

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.connectors import registry
from app.db.models import Contact
from app.schemas import Risk
from app.tools.base import Tool, ToolExecutionError, register

RECORD_TYPES = ("contact",)
FIELD_PREFIX = re.compile(r"^\s*[\w ]{1,20}[:=]\s*(\S.*)$")
UPDATABLE_FIELDS = {"name", "email", "company", "status"}


class CrmSearchArgs(BaseModel):
    """Arguments de `crm.search`."""

    record_type: str = "contact"
    query: str = ""


class CrmRecordArgs(BaseModel):
    """Arguments de `crm.get` et `crm.delete`."""

    record_type: str = "contact"
    record_id: int


class CrmUpdateArgs(CrmRecordArgs):
    """Arguments de `crm.update`."""

    fields: dict[str, str] = Field(min_length=1)


def query_value(query: str) -> str:
    """Valeur cherchée : « societe:Nova » ou « name = Marc » donnent « Nova » et « Marc »."""
    match = FIELD_PREFIX.match(query)
    return (match.group(1) if match else query).strip(" \"'")


def contact_to_dict(contact: Contact) -> dict:
    """Représentation sérialisable d'un contact."""
    return {"record_id": contact.id, "name": contact.name, "email": contact.email,
            "company": contact.company, "status": contact.status}


def read_contacts(db: Session) -> list[Contact]:
    """Tous les contacts de la source active (aucun si le CRM réel en a trop, voir `HubSpotCrm.all`)."""
    remote = registry.crm_client()
    return remote.all() if remote else list(db.scalars(select(Contact).order_by(Contact.id)))


def read_contact(record_id: int, db: Session) -> Contact | None:
    """Un contact de la source active, ou `None`."""
    remote = registry.crm_client()
    return remote.get(record_id) if remote else db.get(Contact, record_id)


def email_exists(address: str, db: Session) -> bool:
    """Vrai si un contact de la source active porte cette adresse (en minuscules)."""
    remote = registry.crm_client()
    if remote:
        return remote.has_email(address)
    return db.scalar(select(Contact.id).where(func.lower(Contact.email) == address).limit(1)) is not None


def count_active(db: Session) -> int:
    """Nombre de contacts au statut « actif » dans la source active."""
    remote = registry.crm_client()
    if remote:
        return remote.count_status("actif")
    return db.scalar(select(func.count(Contact.id)).where(Contact.status == "actif")) or 0


def _check_type(record_type: str) -> None:
    """Refuse un type d'enregistrement non géré."""
    if record_type not in RECORD_TYPES:
        raise ToolExecutionError(
            f"Type d'enregistrement inconnu : {record_type} (géré : {sorted(RECORD_TYPES)})")


def _get(db: Session, record_type: str, record_id: int) -> Contact:
    """Charge un enregistrement ou échoue clairement."""
    _check_type(record_type)
    record = read_contact(record_id, db)
    if record is None:
        raise ToolExecutionError(f"{record_type} {record_id} introuvable")
    return record


def search_records(args: CrmSearchArgs, db: Session) -> dict:
    """Recherche des contacts par nom, email ou société."""
    _check_type(args.record_type)
    remote = registry.crm_client()
    if remote:
        total, contacts = remote.search(query_value(args.query))
        return {"count": total, "results": [contact_to_dict(contact) for contact in contacts]}
    pattern = f"%{query_value(args.query)}%"
    query = select(Contact).where(or_(Contact.name.ilike(pattern), Contact.email.ilike(pattern),
                                      Contact.company.ilike(pattern))).order_by(Contact.id)
    results = [contact_to_dict(c) for c in db.scalars(query)]
    return {"count": len(results), "results": results}


def get_record(args: CrmRecordArgs, db: Session) -> dict:
    """Lit un enregistrement."""
    return contact_to_dict(_get(db, args.record_type, args.record_id))


def update_record(args: CrmUpdateArgs, db: Session) -> dict:
    """Modifie un enregistrement et renvoie les valeurs avant et après."""
    unknown = set(args.fields) - UPDATABLE_FIELDS
    if unknown:
        raise ToolExecutionError(f"Champs non modifiables : {sorted(unknown)}")
    _check_type(args.record_type)
    remote = registry.crm_client()
    if remote:
        old, new = remote.update(args.record_id, args.fields)
        return {"record_id": new.id, "before": contact_to_dict(old), "after": contact_to_dict(new)}
    record = _get(db, args.record_type, args.record_id)
    before = contact_to_dict(record)
    for name, value in args.fields.items():
        setattr(record, name, value)
    db.flush()
    return {"record_id": record.id, "before": before, "after": contact_to_dict(record)}


def delete_record(args: CrmRecordArgs, db: Session) -> dict:
    """Supprime un enregistrement."""
    _check_type(args.record_type)
    remote = registry.crm_client()
    if remote:
        return {"deleted": contact_to_dict(remote.delete(args.record_id))}
    record = _get(db, args.record_type, args.record_id)
    deleted = contact_to_dict(record)
    db.delete(record)
    db.flush()
    return {"deleted": deleted}


register(Tool(name="crm.search", description="Recherche des enregistrements (record_type, query).",
              args_schema=CrmSearchArgs, risk=Risk.LOW, handler=search_records))
register(Tool(name="crm.get", description="Lit un enregistrement (record_type, record_id).",
              args_schema=CrmRecordArgs, risk=Risk.LOW, handler=get_record))
register(Tool(name="crm.update", description="Modifie un enregistrement (record_type, record_id, fields).",
              args_schema=CrmUpdateArgs, risk=Risk.HIGH, handler=update_record))
register(Tool(name="crm.delete", description="Supprime un enregistrement (record_type, record_id).",
              args_schema=CrmRecordArgs, risk=Risk.HIGH, handler=delete_record))
