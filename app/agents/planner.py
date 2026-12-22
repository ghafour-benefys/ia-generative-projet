"""Agent planificateur : plan d'actions validé, avec une replanification."""
from __future__ import annotations

from typing import Callable

from pydantic import ValidationError

from app.agents.grounding import plan_grounding_error, user_text
from app.agents.plan_policy import plan_policy_error
from app.agents.workers import REF_RE
from app.db.audit import llm_logger, log_event
from app.db.requests import update_request
from app.db.session import session_scope
from app.llm import EventLogger, LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import Intent, Plan, Step
from app.state import AgentState
from app.tools.base import REGISTRY

MAX_PLANNING_ATTEMPTS = 2
AGENT_COMPLETED_ARGS = {"email.draft": {"subject", "body"}}


def catalogue() -> str:
    """Catalogue en lecture : noms et descriptions des outils du registre."""
    return "\n".join(f"- {tool.name} : {tool.description}" for tool in REGISTRY.values())


def make_plan(intent: Intent, raw_message: str, history: list[dict], *,
              error: str | None = None, logger: EventLogger | None = None) -> Plan:
    """Demande un plan au LLM et neutralise les champs réservés au code."""
    context = {"intent": intent.model_dump(mode="json", exclude_none=True), "error": error}
    user = f"{wrap_context(context)}\n{format_history(raw_message, history)}"
    plan = call_structured(load_prompt("planner", catalogue=catalogue()), user, Plan, logger=logger)
    return sanitize_plan(plan)


def step_refs(step: Step) -> dict[str, int]:
    """Arguments d'une étape qui référencent le résultat d'une autre (`$1.champ`)."""
    refs: dict[str, int] = {}
    for name, value in step.args.items():
        match = REF_RE.match(value) if isinstance(value, str) else None
        if match:
            refs[name] = int(match.group(1))
    return refs


def sanitize_plan(plan: Plan) -> Plan:
    """Écrase risque, statut et résultat venus du LLM ; complète les dépendances."""
    steps = []
    for step in plan.steps:
        depends = sorted(set(step.depends_on) | set(step_refs(step).values()))
        steps.append(step.model_copy(update={"risk": None, "status": "pending",
                                             "result": None, "depends_on": depends}))
    return plan.model_copy(update={"steps": steps})


def _args_error(step: Step) -> str | None:
    """Valide les arguments, hors champs référencés ou complétés par l'agent métier."""
    refs = step_refs(step)
    try:
        REGISTRY[step.tool].args_schema.model_validate(step.args)
    except ValidationError as exc:
        optional = refs.keys() | AGENT_COMPLETED_ARGS.get(step.tool, set())
        errors = [e for e in exc.errors() if not (e["loc"] and e["loc"][0] in optional)]
        if errors:
            details = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in errors)
            return f"étape {step.id} ({step.tool}) : arguments invalides ({details})"
    return None


def validate_plan(plan: Plan) -> str | None:
    """Renvoie la première anomalie du plan, ou `None` s'il est exécutable."""
    if not plan.steps:
        return "le plan ne contient aucune étape"
    seen: set[int] = set()
    for step in plan.steps:
        if step.id in seen:
            return f"identifiant d'étape en double : {step.id}"
        if step.tool not in REGISTRY:
            return f"étape {step.id} : outil inconnu « {step.tool} »"
        if any(dep not in seen for dep in step.depends_on):
            return f"étape {step.id} : dépend d'une étape absente ou postérieure"
        error = _args_error(step)
        if error:
            return error
        seen.add(step.id)
    return None


def plan_attempts(intent: Intent, raw_message: str, history: list[dict], *,
                  logger: EventLogger | None = None,
                  check: Callable[[Plan], str | None] | None = None
                  ) -> list[tuple[Plan, str | None]]:
    """Planifie, puis replanifie une fois si le plan est refusé ; renvoie chaque essai.

    Contrôles, dans l'ordre : plan bien formé, règles de forme par intention, puis `check`
    (valeurs inventées). Le dernier essai est celui qui compte.
    """
    attempts: list[tuple[Plan, str | None]] = []
    error = None
    for _ in range(MAX_PLANNING_ATTEMPTS):
        plan = make_plan(intent, raw_message, history, error=error, logger=logger)
        error = (validate_plan(plan) or plan_policy_error(plan, intent.intent)
                 or (check(plan) if check else None))
        attempts.append((plan, error))
        if error is None:
            break
    return attempts


def plan_with_retry(intent: Intent, raw_message: str, history: list[dict], *,
                    logger: EventLogger | None = None,
                    check: Callable[[Plan], str | None] | None = None) -> tuple[Plan, str | None]:
    """Renvoie le dernier plan obtenu et, s'il reste refusé, le message d'échec."""
    plan, error = plan_attempts(intent, raw_message, history, logger=logger, check=check)[-1]
    return plan, (f"Plan invalide après une replanification : {error}" if error else None)


def _grounding_error(plan: Plan, state: AgentState) -> str | None:
    """Anomalie si le plan utilise une adresse, un identifiant ou un client inventé."""
    with session_scope() as db:
        return plan_grounding_error(plan, user_text(state["raw_message"], state["history"]),
                                    db, state["request_id"])


def planner_node(state: AgentState) -> dict:
    """Nœud du graphe : remplit `plan`, ou `error` si aucun plan valide n'est obtenu."""
    request_id, intent = state["request_id"], state["intent"]
    try:
        plan, error = plan_with_retry(intent, state["raw_message"], state["history"],
                                      logger=llm_logger(request_id, "planner"),
                                      check=lambda plan: _grounding_error(plan, state))
    except (LLMOutputError, LLMUnavailableError) as exc:
        plan, error = Plan(steps=[], summary=""), f"Planification impossible : {exc}"
    plan_json = plan.model_dump(mode="json")
    with session_scope() as db:
        log_event(db, request_id, "planner", "plan_created", {"plan": plan_json, "error": error})
    update_request(request_id, status="planned", intent=intent.model_dump(mode="json"),
                   plan=plan_json)
    return {"plan": plan, "error": error}
