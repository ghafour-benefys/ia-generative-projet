"""Validation humaine : demandes d'approbation, décisions, expiration."""
from __future__ import annotations

from datetime import timedelta

from langgraph.types import interrupt
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.workers import REF_RE, RUNNABLE, cancel_dependents, get_step
from app.config import get_settings
from app.db.audit import log_event
from app.db.models import Approval, utcnow
from app.db.requests import update_request
from app.db.session import session_scope
from app.schemas import ApprovalDecision, Plan
from app.state import AgentState
from app.tools.base import REGISTRY, VALID_APPROVAL_STATUSES, args_hash

DECISIONS = {"approve": "approved", "edit": "edited", "reject": "rejected"}
REFUSAL_REASONS = {"rejected": "Refusé par le validateur", "expired": "Approbation expirée"}


class DecisionError(Exception):
    """Décision impossible : approbation déjà traitée ou contenu invalide."""


def latest_approval(db: Session, request_id: str, step_id: int) -> Approval | None:
    """Dernière approbation enregistrée pour une étape."""
    return db.scalar(select(Approval).where(Approval.request_id == request_id,
                                            Approval.step_id == step_id)
                     .order_by(Approval.id.desc()))


def request_approvals(state: AgentState) -> None:
    """Crée une ligne `approvals` (pending) par étape sensible, une seule fois."""
    request_id, plan = state["request_id"], state["plan"]
    with session_scope() as db:
        for step_id in state["pending_approvals"]:
            if latest_approval(db, request_id, step_id) is not None:
                continue
            step = get_step(plan, step_id)
            db.add(Approval(request_id=request_id, step_id=step.id, tool=step.tool,
                            args=step.args, args_hash=args_hash(step.args)))
            log_event(db, request_id, "approval", "approval_requested",
                      {"step_id": step.id, "tool": step.tool, "args": step.args})


def apply_decisions(state: AgentState) -> Plan:
    """Reporte dans le plan les décisions lues dans la table `approvals`."""
    plan = state["plan"].model_copy(deep=True)
    with session_scope() as db:
        for step in plan.steps:
            if step.id not in state["pending_approvals"] or step.status != "pending":
                continue
            approval = latest_approval(db, state["request_id"], step.id)
            if approval.status in VALID_APPROVAL_STATUSES:
                step.args, step.status = dict(approval.args), "approved"
                continue
            reason = REFUSAL_REASONS[approval.status]
            detail = f"{reason} : {approval.comment}" if approval.comment else reason
            step.status, step.result = "rejected", {"error": detail}
            cancel_dependents(plan, step.id, "rejected", "refusée")
    return plan


def approval_node(state: AgentState) -> dict:
    """Nœud du graphe : met la demande en pause jusqu'aux décisions humaines."""
    request_id = state["request_id"]
    request_approvals(state)
    update_request(request_id, status="awaiting_approval")
    interrupt({"type": "approval", "steps": state["pending_approvals"]})
    plan = apply_decisions(state)
    update_request(request_id, plan=plan.model_dump(mode="json"))
    return {"plan": plan, "pending_approvals": []}


def route_after_risk_gate(state: AgentState) -> str:
    """Vers la validation s'il existe une étape à risque élevé."""
    return "approval" if state["pending_approvals"] else "dispatcher"


def route_after_approval(state: AgentState) -> str:
    """Vers la synthèse si tout est refusé, sinon vers l'exécution."""
    runnable = any(step.status in RUNNABLE for step in state["plan"].steps)
    return "dispatcher" if runnable else "summarizer"


def _check_edited_args(tool: str, args: dict) -> None:
    """Valide des arguments corrigés, hors références entre étapes."""
    refs = {name for name, value in args.items() if isinstance(value, str) and REF_RE.match(value)}
    try:
        REGISTRY[tool].args_schema.model_validate(args)
    except ValidationError as exc:
        errors = [e for e in exc.errors() if not (e["loc"] and e["loc"][0] in refs)]
        if errors:
            raise DecisionError(f"Arguments modifiés invalides : {errors[0]['msg']}") from exc


def has_pending(db: Session, request_id: str) -> bool:
    """Vrai s'il reste une approbation en attente pour la demande."""
    return db.scalar(select(Approval.id).where(Approval.request_id == request_id,
                                               Approval.status == "pending").limit(1)) is not None


def decide(db: Session, approval_id: int, decision: ApprovalDecision,
           decided_by: str) -> Approval:
    """Enregistre une décision (approve | edit | reject) sur une approbation en attente."""
    approval = db.get(Approval, approval_id)
    if approval is None:
        raise LookupError(f"Approbation {approval_id} introuvable")
    if approval.status != "pending":
        raise DecisionError(f"Approbation déjà traitée (statut : {approval.status})")
    if decision.decision not in DECISIONS:
        raise DecisionError(f"Décision inconnue : {decision.decision} (approve | edit | reject)")
    if decision.decision == "edit":
        if not decision.edited_args:
            raise DecisionError("La décision « edit » exige `edited_args`")
        _check_edited_args(approval.tool, decision.edited_args)
        approval.args, approval.args_hash = decision.edited_args, args_hash(decision.edited_args)
    approval.status, approval.comment = DECISIONS[decision.decision], decision.comment
    approval.decided_by, approval.decided_at = decided_by, utcnow()
    log_event(db, approval.request_id, f"user:{decided_by}", "approval_decided",
              {"approval_id": approval.id, "step_id": approval.step_id,
               "decision": approval.status, "comment": decision.comment})
    return approval


def expire_stale_approvals(db: Session) -> list[str]:
    """Expire les approbations trop anciennes ; renvoie les demandes à reprendre."""
    limit = utcnow() - timedelta(hours=get_settings().approval_timeout_hours)
    stale = db.scalars(select(Approval).where(Approval.status == "pending",
                                              Approval.created_at < limit)).all()
    for approval in stale:
        approval.status, approval.decided_by, approval.decided_at = "expired", "system", utcnow()
        log_event(db, approval.request_id, "system", "approval_decided",
                  {"approval_id": approval.id, "step_id": approval.step_id, "decision": "expired"})
    db.flush()
    touched = {approval.request_id for approval in stale}
    return sorted(request_id for request_id in touched if not has_pending(db, request_id))
