"""Outils du CRM simulé (enregistrements de type « contact »)."""
from __future__ import annotations

import re

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import Contact
from app.schemas import Risk
from app.tools.base import Tool, ToolExecutionError, register

RECORD_MODELS = {"contact": Contact}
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


def _check_type(record_type: str) -> None:
    """Refuse un type d'enregistrement non géré."""
    if record_type not in RECORD_MODELS:
        raise ToolExecutionError(
            f"Type d'enregistrement inconnu : {record_type} (géré : {sorted(RECORD_MODELS)})")


def _get(db: Session, record_type: str, record_id: int) -> Contact:
    """Charge un enregistrement ou échoue clairement."""
    _check_type(record_type)
    record = db.get(RECORD_MODELS[record_type], record_id)
    if record is None:
        raise ToolExecutionError(f"{record_type} {record_id} introuvable")
    return record


def search_records(args: CrmSearchArgs, db: Session) -> dict:
    """Recherche des contacts par nom, email ou société."""
    _check_type(args.record_type)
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
    record = _get(db, args.record_type, args.record_id)
    before = contact_to_dict(record)
    for name, value in args.fields.items():
        setattr(record, name, value)
    db.flush()
    return {"record_id": record.id, "before": before, "after": contact_to_dict(record)}


def delete_record(args: CrmRecordArgs, db: Session) -> dict:
    """Supprime un enregistrement."""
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
