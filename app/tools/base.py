"""Classe Tool, registre et exécution contrôlée des outils."""
from __future__ import annotations

import hashlib
import json
import time
from typing import Callable

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.audit import log_event
from app.db.models import Approval
from app.schemas import Risk

__all__ = ["Risk", "Tool", "REGISTRY", "register", "execute", "args_hash", "effective_risk",
           "ToolError", "UnknownToolError", "ToolArgsError", "ApprovalRequiredError",
           "ToolExecutionError"]

RISK_ORDER = {Risk.LOW: 0, Risk.MEDIUM: 1, Risk.HIGH: 2}
VALID_APPROVAL_STATUSES = ("approved", "edited")


class ToolError(Exception):
    """Erreur générique d'exécution d'outil."""


class UnknownToolError(ToolError):
    """L'outil demandé n'est pas dans le registre."""


class ToolArgsError(ToolError):
    """Les arguments ne respectent pas le schéma de l'outil."""


class ApprovalRequiredError(ToolError):
    """Outil à risque élevé appelé sans approbation valide."""


class ToolExecutionError(ToolError):
    """L'outil a échoué pendant son exécution."""


class Tool(BaseModel):
    """Description d'un outil métier."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    description: str
    args_schema: type[BaseModel]
    risk: Risk
    handler: Callable[[BaseModel, Session], dict]


REGISTRY: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    """Ajoute un outil au registre."""
    REGISTRY[tool.name] = tool


def args_hash(args: dict) -> str:
    """Empreinte stable des arguments (SHA-256 du JSON trié)."""
    canonical = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def effective_risk(name: str, args: dict) -> Risk:
    """Risque réel d'un appel : celui du registre, relevé par les règles du code."""
    risk = REGISTRY[name].risk
    if name.startswith("email.") and _is_external(args.get("to")):
        return Risk.HIGH
    return risk


def _is_external(address: object) -> bool:
    """Vrai si l'adresse est hors du domaine interne, ou pas encore connue."""
    if isinstance(address, str) and address.startswith("$"):
        return True  # destinataire encore inconnu (référence à une autre étape) : prudence
    if not isinstance(address, str) or "@" not in address:
        return False
    domain = address.rsplit("@", 1)[1].strip().lower()
    return domain != get_settings().internal_email_domain


def execute(name: str, args: dict, db: Session, *, request_id: str | None = None,
            step_id: int | None = None, approval_args: dict | None = None,
            min_risk: Risk | None = None) -> dict:
    """Valide les arguments, exécute, journalise, renvoie le résultat.

    Un appel à risque élevé n'est exécuté que si une approbation valide existe
    pour (`request_id`, `step_id`) avec la même empreinte d'arguments.
    `approval_args` désigne les arguments tels qu'approuvés (avant résolution
    des références entre étapes) ; `min_risk` relève le risque (règles du plan).
    """
    actor = f"tool:{name}"
    started = time.perf_counter()
    try:
        result = _run(name, args, db, request_id, step_id, approval_args, min_risk)
    except ToolError as exc:
        log_event(db, request_id, actor, "tool_failed",
                  {"args": args, "step_id": step_id, "error": str(exc)}, _elapsed(started))
        raise
    log_event(db, request_id, actor, "tool_called",
              {"args": args, "step_id": step_id, "result": result}, _elapsed(started))
    return result


def _run(name: str, args: dict, db: Session, request_id: str | None, step_id: int | None,
         approval_args: dict | None, min_risk: Risk | None) -> dict:
    """Enchaîne contrôle du registre, validation, garde d'approbation et exécution."""
    tool = REGISTRY.get(name)
    if tool is None:
        raise UnknownToolError(f"Outil inconnu : {name}")
    try:
        parsed = tool.args_schema.model_validate(args)
    except ValidationError as exc:
        raise ToolArgsError(f"Arguments invalides pour {name} : {exc}") from exc
    risk = max(effective_risk(name, args), min_risk or Risk.LOW, key=RISK_ORDER.__getitem__)
    if risk is Risk.HIGH:
        _require_approval(db, name, approval_args if approval_args is not None else args,
                          request_id, step_id)
    db.info["request_id"] = request_id
    try:
        with db.begin_nested():
            return tool.handler(parsed, db)
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - toute panne d'outil devient une étape en échec
        raise ToolExecutionError(f"Échec de {name} : {exc}") from exc


def _require_approval(db: Session, name: str, args: dict,
                      request_id: str | None, step_id: int | None) -> None:
    """Lève `ApprovalRequiredError` sans approbation valide pour ces arguments."""
    if request_id is None or step_id is None:
        raise ApprovalRequiredError(f"{name} exige une approbation (demande ou étape inconnue)")
    approval = db.scalar(
        select(Approval).where(
            Approval.request_id == request_id, Approval.step_id == step_id,
            Approval.tool == name, Approval.status.in_(VALID_APPROVAL_STATUSES),
        ).order_by(Approval.id.desc())
    )
    if approval is None:
        raise ApprovalRequiredError(f"{name} exige une approbation : aucune approbation valide")
    if approval.args_hash != args_hash(args):
        raise ApprovalRequiredError(
            f"{name} : les arguments ont changé depuis l'approbation, elle ne vaut plus")


def _elapsed(started: float) -> int:
    """Durée écoulée en millisecondes."""
    return int((time.perf_counter() - started) * 1000)
