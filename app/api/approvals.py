"""Routes de validation humaine : file d'attente et décisions."""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import User, is_same_user, require_validator
from app.agents.approval import DecisionError, decide, expire_stale_approvals, has_pending
from app.config import SIMULATED, get_settings
from app.connectors import registry
from app.db.models import Approval, Request
from app.db.session import session_scope
from app.graph import resume_request
from app.schemas import ApprovalDecision, Risk
from app.tools.base import ToolError, effective_risk
from app.tools.crm import contact_to_dict, read_contact
from app.tools.tasks import read_task, task_to_dict

router = APIRouter(tags=["approvals"])

ACTIONS = {
    "email.send": "Envoyer un email à {to}",
    "email.draft": "Enregistrer un brouillon d'email pour {to}",
    "crm.update": "Modifier l'enregistrement {record_type} n° {record_id}",
    "crm.delete": "SUPPRESSION de l'enregistrement {record_type} n° {record_id}",
    "tasks.update": "Modifier la tâche n° {task_id}",
    "tasks.delete": "SUPPRESSION de la tâche n° {task_id}",
}
REMOTE_TTL_S = 15  # l'interface relit souvent la file : un service réel n'est pas rappelé à chaque fois
_remote_cache: dict[tuple, tuple[float, dict | None, bool]] = {}
RECORD_LABEL_FIELDS = ("name", "title", "company", "email", "assignee")
FIELD_LABELS = {"status": "statut", "name": "nom", "email": "email", "company": "société",
                "title": "titre", "assignee": "responsable", "due_date": "échéance",
                "description": "description"}


class DecisionIn(BaseModel):
    """Corps de `POST /approvals/{id}/decision`."""

    decision: Literal["approve", "edit", "reject"]
    edited_args: dict | None = None
    comment: str | None = None


def _plan_step(request: Request | None, step_id: int) -> dict | None:
    """Étape du plan enregistré portant cet identifiant."""
    steps = (request.plan or {}).get("steps", []) if request else []
    return next((step for step in steps if step["id"] == step_id), None)


def _email_content(request: Request | None, approval: Approval) -> dict:
    """Destinataire, objet et corps de l'email concerné (brouillon de l'étape liée)."""
    if approval.tool == "email.draft":
        return dict(approval.args)
    step = _plan_step(request, approval.step_id) or {}
    for dependency in step.get("depends_on", []):
        source = _plan_step(request, dependency)
        if source and source["tool"] == "email.draft":
            return dict(source["args"])
    return {}


def _is_external_email(email: dict) -> bool:
    """Vrai si la règle de risque juge le destinataire externe (ou pas encore connu)."""
    return bool(email) and effective_risk("email.draft", email) is Risk.HIGH


def _as_int(value: object) -> int | None:
    """Convertit un identifiant en entier, ou `None` s'il n'en est pas un."""
    try:
        return int(str(value))
    except ValueError:
        return None


def _current_values(db: Session, approval: Approval) -> dict | None:
    """Valeurs actuelles de l'enregistrement visé par une modification ou suppression."""
    args = approval.args
    if approval.tool.startswith("crm."):
        record_id = _as_int(args.get("record_id"))
        record = read_contact(record_id, db) if record_id is not None else None
        return contact_to_dict(record) if record else None
    if approval.tool.startswith("tasks."):
        task_id = _as_int(args.get("task_id"))
        task = read_task(task_id, db) if task_id is not None else None
        return task_to_dict(task) if task else None
    return None


def _is_remote(tool: str) -> bool:
    """Vrai si les enregistrements de cet outil viennent d'un service réel."""
    domain = registry.connector_status().get(tool.split(".")[0])
    return domain is not None and domain["mode"] != SIMULATED


def _displayed_values(db: Session, approval: Approval) -> tuple[dict | None, bool]:
    """Valeurs actuelles et si elles ont pu être lues ; un service en panne ne bloque pas la file.

    Un service réel n'est interrogé que pour une validation en attente, et une panne n'est
    constatée qu'une fois par service pendant `REMOTE_TTL_S`.
    """
    if not _is_remote(approval.tool):
        return _current_values(db, approval), True
    if approval.status != "pending":
        return None, False
    domain = approval.tool.split(".")[0]
    key = (domain, str(approval.args.get("record_id", approval.args.get("task_id"))))
    for known_key in ((domain,), key):
        read_at, record, known = _remote_cache.get(known_key, (0.0, None, False))
        if read_at and time.monotonic() - read_at < REMOTE_TTL_S:
            return record, known
    try:
        record, known = _current_values(db, approval), True
    except ToolError:
        key, record, known = (domain,), None, False
    _remote_cache[key] = (time.monotonic(), record, known)
    return record, known


def _action(approval: Approval, labels: dict, record: dict | None, known: bool) -> str:
    """Action en langage clair ; une suppression nomme l'enregistrement qui sera supprimé."""
    action = ACTIONS.get(approval.tool, approval.tool).format_map(labels)
    if not known:
        pending = approval.status == "pending"
        return f"{action} (valeurs actuelles illisibles : service injoignable)" if pending else action
    if not approval.tool.endswith(".delete"):
        return action
    if record is None:
        return f"{action} (enregistrement introuvable)"
    details = [str(record[name]) for name in RECORD_LABEL_FIELDS if record.get(name)]
    return f"{action} : {', '.join(details)}"


def changed_fields(before: dict | None, after: dict | None) -> list[dict]:
    """Champs dont la valeur change : libellé, valeur avant, valeur après."""
    before = before or {}
    return [{"field": FIELD_LABELS.get(name, name), "before": before.get(name), "after": value}
            for name, value in (after or {}).items() if before.get(name) != value]


def describe(db: Session, approval: Approval) -> dict:
    """Ce que voit le validateur (section 10.2)."""
    request = db.get(Request, approval.request_id)
    email = _email_content(request, approval) if approval.tool.startswith("email.") else {}
    labels = {"to": "?", "record_type": "?", "record_id": "?", "task_id": "?",
              **email, **approval.args}
    record, known = _displayed_values(db, approval)
    return {
        "id": approval.id, "request_id": approval.request_id, "step_id": approval.step_id,
        "tool": approval.tool, "args": approval.args, "status": approval.status,
        "action": _action(approval, labels, record, known),
        "deletion": approval.tool.endswith(".delete"),
        "raw_message": request.raw_message if request else None,
        "requested_by": request.user_id if request else None,
        "role_separation": get_settings().role_separation,
        "email": email or None,
        "external_recipient": _is_external_email(email),
        "before": record,
        "after": approval.args.get("fields"),
        "changes": changed_fields(record, approval.args.get("fields")),
        "decided_by": approval.decided_by, "comment": approval.comment,
        "created_at": approval.created_at.isoformat(),
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
    }


def _expire(db: Session, background: BackgroundTasks) -> None:
    """Expire les approbations trop anciennes et relance les demandes concernées."""
    for request_id in expire_stale_approvals(db):
        background.add_task(resume_request, request_id, "expired")


def _refuse_own_request(db: Session, approval_id: int, decision: str, user: User) -> None:
    """Séparation des rôles : 403 si un validateur valide sa propre demande ; la refuser reste permis."""
    if decision == "reject" or not get_settings().role_separation:
        return
    approval = db.get(Approval, approval_id)
    request = db.get(Request, approval.request_id) if approval else None
    if request and is_same_user(request.user_id, user.user_id):
        raise HTTPException(status_code=403, detail="Séparation des rôles : vous ne pouvez pas valider "
                                                    "votre propre demande")


@router.get("/approvals")
def list_approvals(background: BackgroundTasks, status: str = "pending") -> list[dict]:
    """File des validations, filtrée par statut (`all` pour tout voir)."""
    with session_scope() as db:
        _expire(db, background)
        query = select(Approval).order_by(Approval.id)
        if status != "all":
            query = query.where(Approval.status == status)
        return [describe(db, approval) for approval in db.scalars(query)]


@router.post("/approvals/{approval_id}/decision")
def post_decision(approval_id: int, body: DecisionIn, background: BackgroundTasks,
                  user: User = Depends(require_validator)) -> dict:
    """Enregistre la décision d'un validateur ; le graphe reprend quand plus rien n'est en attente."""
    with session_scope() as db:
        _expire(db, background)
        _refuse_own_request(db, approval_id, body.decision, user)
        try:
            approval = decide(db, approval_id, ApprovalDecision(step_id=0, **body.model_dump()),
                              user.user_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DecisionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        resumed = not has_pending(db, approval.request_id)
        result = {**describe(db, approval), "resumed": resumed}
    if resumed:
        background.add_task(resume_request, approval.request_id, "decided")
    return result
