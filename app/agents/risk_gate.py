"""Garde de risque : le niveau de risque est fixé par le code, jamais par le LLM."""
from __future__ import annotations

from app.db.requests import update_request
from app.schemas import Plan, Risk, Step
from app.state import AgentState
from app.tools.base import REGISTRY, effective_risk

MODIFYING_SUFFIXES = (".update", ".delete")
MAX_MODIFIED_RECORDS = 5


def fail_plan(plan: Plan, reason: str) -> Plan:
    """Marque en échec toutes les étapes non terminées."""
    steps = [step.model_copy(update={"status": "failed", "result": {"error": reason}})
             if step.status in ("pending", "approved") else step for step in plan.steps]
    return plan.model_copy(update={"steps": steps})


def _is_modification(step: Step) -> bool:
    """Vrai si l'étape modifie ou supprime un enregistrement."""
    return step.tool.endswith(MODIFYING_SUFFIXES)


def assign_risks(plan: Plan) -> Plan:
    """Fixe le risque de chaque étape en écrasant toute valeur existante."""
    mass_change = sum(1 for step in plan.steps if _is_modification(step)) > MAX_MODIFIED_RECORDS
    steps = []
    for step in plan.steps:
        risk = effective_risk(step.tool, step.args)
        if mass_change and _is_modification(step):
            risk = Risk.HIGH
        steps.append(step.model_copy(update={"risk": risk}))
    return plan.model_copy(update={"steps": steps})


def risk_gate_node(state: AgentState) -> dict:
    """Nœud du graphe : trie les étapes par risque et liste celles à faire approuver."""
    plan, error = state["plan"], state["error"]
    unknown = [step.tool for step in plan.steps if step.tool not in REGISTRY]
    if unknown and not error:
        error = f"Outil absent du registre : {unknown[0]}"
    if error:
        plan, pending = fail_plan(plan, error), []
    else:
        plan = assign_risks(plan)
        pending = [step.id for step in plan.steps if step.risk is Risk.HIGH]
    update_request(state["request_id"], plan=plan.model_dump(mode="json"))
    return {"plan": plan, "pending_approvals": pending, "error": error}
