"""Exécution d'une étape de plan, commune à tous les agents métier."""
from __future__ import annotations

import re
from typing import Callable

from sqlalchemy.orm import Session

from app.db.requests import update_request
from app.db.session import session_scope
from app.schemas import Plan, Step
from app.state import AgentState
from app.tools.base import REGISTRY, ToolError, execute

REF_RE = re.compile(r"^\$(\d+)\.([\w.]+)$")
RUNNABLE = ("pending", "approved")
Prepare = Callable[[AgentState, Step, dict, Session], dict]


class StepReferenceError(ToolError):
    """Une référence `$n.champ` ne peut pas être résolue."""


def get_step(plan: Plan, step_id: int) -> Step:
    """Renvoie l'étape portant cet identifiant."""
    return next(step for step in plan.steps if step.id == step_id)


def next_step_id(plan: Plan) -> int | None:
    """Première étape exécutable : non terminée et dont les dépendances sont faites."""
    done = {step.id for step in plan.steps if step.status == "done"}
    for step in plan.steps:
        if step.status in RUNNABLE and set(step.depends_on) <= done:
            return step.id
    return None


def _lookup(result: object, path: str, ref: str) -> object:
    """Suit un chemin pointé (`results.0.email`) dans un résultat d'étape."""
    current = result
    for part in path.split("."):
        try:
            current = current[int(part)] if isinstance(current, list) else current[part]
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise StepReferenceError(f"Référence {ref} introuvable dans le résultat") from exc
    return current


def resolve_refs(args: dict, plan: Plan) -> dict:
    """Remplace les valeurs `$n.champ` par le résultat de l'étape n."""
    resolved = {}
    for name, value in args.items():
        match = REF_RE.match(value) if isinstance(value, str) else None
        if match:
            source = get_step(plan, int(match.group(1)))
            value = _lookup(source.result or {}, match.group(2), value)
        resolved[name] = value
    return resolved


def cancel_dependents(plan: Plan, step_id: int, status: str, reason: str) -> None:
    """Annule, en cascade, les étapes qui dépendent d'une étape non réalisée."""
    blocked = {step_id}
    for step in plan.steps:
        if step.status in RUNNABLE and blocked & set(step.depends_on):
            step.status = status
            step.result = {"error": f"Annulée : dépend de l'étape {step_id} ({reason})"}
            blocked.add(step.id)


class ToolNotAllowedError(ToolError):
    """L'outil demandé n'appartient pas au périmètre de l'agent."""


def is_allowed(tool: str, allowed: tuple[str, ...]) -> bool:
    """Vrai si l'outil correspond à un nom exact ou à un préfixe `famille.`."""
    return any(tool == rule or (rule.endswith(".") and tool.startswith(rule)) for rule in allowed)


def describe_tools(allowed: tuple[str, ...]) -> str:
    """Description des seuls outils visibles par un agent."""
    return "\n".join(f"- {tool.name} : {tool.description}" for tool in REGISTRY.values()
                     if is_allowed(tool.name, allowed))


def run_step(state: AgentState, allowed: tuple[str, ...],
             prepare: Prepare | None = None) -> dict:
    """Exécute l'étape courante si l'outil est permis à l'agent ; met l'état à jour.

    `prepare` laisse l'agent compléter les arguments résolus avant l'appel.
    """
    plan = state["plan"].model_copy(deep=True)
    step = get_step(plan, state["current_step"])
    with session_scope() as db:
        try:
            if not is_allowed(step.tool, allowed):
                raise ToolNotAllowedError(f"{step.tool} est hors du périmètre de cet agent")
            args = resolve_refs(step.args, plan)
            if prepare is not None:
                args = prepare(state, step, args, db)
            step.result = execute(step.tool, args, db, request_id=state["request_id"],
                                  step_id=step.id, approval_args=step.args, min_risk=step.risk)
            step.status = "done"
        except ToolError as exc:
            step.status, step.result = "failed", {"error": str(exc)}
            cancel_dependents(plan, step.id, "failed", "en échec")
    update_request(state["request_id"], plan=plan.model_dump(mode="json"))
    outcome = {"step_id": step.id, "tool": step.tool, "status": step.status, "result": step.result}
    return {"plan": plan, "results": state["results"] + [outcome]}
