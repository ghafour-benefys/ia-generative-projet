"""Agent planificateur : plan d'actions validé, avec une replanification."""
from __future__ import annotations

from functools import lru_cache
from typing import Callable, NamedTuple

from pydantic import Field, ValidationError, create_model

from app.agents.grounding import (clean_task_filters, designated_number, plan_grounding_error,
                                  user_text)
from app.agents.plan_policy import (MAX_STEPS, REPEATED, drop_reason, enforce_policy,
                                    limits_error)
from app.agents.workers import REF_RE
from app.agents.workers.email_agent import clean_signature
from app.db.audit import llm_logger, log_event
from app.db.requests import update_request
from app.db.session import session_scope
from app.llm import EventLogger, LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import Intent, IntentType, Plan, Step
from app.state import AgentState
from app.tools.base import REGISTRY
from app.tools.email import unfilled_fields

MAX_PLANNING_ATTEMPTS = 2
AGENT_COMPLETED_ARGS = {"email.draft": {"subject", "body"}}
CODE_ONLY_ENTITIES = {"date_text"}
# Dates calculées par le code : (intention, outil) -> arguments repris de l'intention.
DATE_ARGS = {("creer_tache", "tasks.create"): ("due_date",),
             ("generer_rapport", "reports.generate"): ("period_start", "period_end")}

# Outils qui modifient un enregistrement -> argument qui porte son numéro.
ID_ARGS = {"tasks.update": "task_id", "tasks.delete": "task_id",
           "crm.update": "record_id", "crm.delete": "record_id"}


class Attempt(NamedTuple):
    """Un essai de planification : plan retenu, anomalie éventuelle, étapes retirées."""

    plan: Plan
    error: str | None
    dropped: tuple[Step, ...] = ()


def catalogue() -> str:
    """Catalogue en lecture : noms et descriptions des outils du registre."""
    return "\n".join(f"- {tool.name} : {tool.description}" for tool in REGISTRY.values())


@lru_cache
def plan_schema(intent: IntentType) -> type[Plan]:
    """Schéma de plan transmis au modèle : la liste d'étapes est bornée au plafond de l'intention.

    La sortie contrainte ne peut alors pas contenir plus d'étapes que `MAX_STEPS` n'en admet ;
    le contrôle du plan reçu reste fait par `plan_policy`.
    """
    bound = Field(json_schema_extra={"maxItems": MAX_STEPS[intent]})
    return create_model("Plan", __base__=Plan, steps=(list[Step], bound))


def make_plan(intent: Intent, raw_message: str, history: list[dict], *,
              error: str | None = None, logger: EventLogger | None = None) -> Plan:
    """Demande un plan au LLM et neutralise les champs réservés au code."""
    context = {"intent": intent.model_dump(mode="json", exclude_none=True,
                                           exclude={"entities": CODE_ONLY_ENTITIES}),
               "error": error}
    user = f"{wrap_context(context)}\n{format_history(raw_message, history)}"
    bounded = call_structured(load_prompt("planner", catalogue=catalogue()), user,
                              plan_schema(intent.intent), logger=logger)
    return sanitize_plan(Plan.model_validate(bounded.model_dump()))


def _dated_args(step: Step, intent: Intent) -> tuple[dict, list[dict]]:
    """Arguments de l'étape avec les dates de l'intention, et la liste des corrections."""
    args, corrections = dict(step.args), []
    for name in DATE_ARGS.get((intent.intent.value, step.tool), ()):
        value = getattr(intent.entities, name)
        wanted, current = (value.isoformat() if value else None), step.args.get(name)
        if (None if current is None else str(current)) == wanted:
            continue
        corrections.append({"step_id": step.id, "arg": name, "from": current, "to": wanted})
        args.pop(name, None)
        if wanted:
            args[name] = wanted
    return args, corrections


def impose_dates(plan: Plan, intent: Intent) -> tuple[Plan, tuple[dict, ...]]:
    """Échéance d'une tâche créée et période d'un rapport : celles que le code a calculées.

    Le planificateur ne choisit pas ces dates ; une date qu'il ajoute sans que l'intention
    en porte une est retirée.
    """
    steps, corrections = [], []
    for step in plan.steps:
        args, changed = _dated_args(step, intent)
        steps.append(step.model_copy(update={"args": args}) if changed else step)
        corrections.extend(changed)
    if not corrections:
        return plan, ()
    return plan.model_copy(update={"steps": steps}), tuple(corrections)


def step_refs(step: Step) -> dict[str, int]:
    """Arguments d'une étape qui référencent le résultat d'une autre (`$1.champ`)."""
    refs: dict[str, int] = {}
    for name, value in step.args.items():
        match = REF_RE.match(value) if isinstance(value, str) else None
        if match:
            refs[name] = int(match.group(1))
    return refs


def _is_usable_id(value: object, earlier: set[int]) -> bool:
    """Vrai pour un numéro, ou pour une référence au résultat d'une étape précédente."""
    if isinstance(value, int) or (isinstance(value, str) and value.strip().isdecimal()):
        return True
    match = REF_RE.match(value) if isinstance(value, str) else None
    return match is not None and int(match.group(1)) in earlier


def _with_id(step: Step, name: str, number: int, earlier: set[int]) -> Step:
    """Étape portant ce numéro ; une dépendance vers elle-même ou une étape suivante est retirée.

    Le petit modèle l'écrit avec sa référence inutilisable : le numéro connu, elle n'a plus d'objet.
    """
    return step.model_copy(update={"args": {**step.args, name: number}, "depends_on": [
        dep for dep in step.depends_on if dep in earlier]})


def impose_ids(plan: Plan, intent: Intent, text: str) -> tuple[Plan, tuple[dict, ...]]:
    """Enregistrement à modifier ou à supprimer : son numéro, si le plan n'en porte aucun d'utilisable.

    Le numéro n'est imposé que si le routeur l'a extrait et si la demande le désigne sans
    ambiguïté. Sinon le plan reste tel quel et sera refusé : jamais de supposition.
    """
    steps, corrections, earlier = [], [], set()
    for step in plan.steps:
        name = ID_ARGS.get(step.tool)
        if name and not _is_usable_id(step.args.get(name), earlier):
            number = designated_number(step.tool.split(".")[0], text)
            if number is not None and str(number) == str(intent.entities.record_id).strip():
                corrections.append({"step_id": step.id, "arg": name,
                                    "from": step.args.get(name), "to": number})
                step = _with_id(step, name, number, earlier)
        steps.append(step)
        earlier.add(step.id)
    if not corrections:
        return plan, ()
    return plan.model_copy(update={"steps": steps}), tuple(corrections)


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
                  check: Callable[[Plan], str | None] | None = None,
                  on_date_fix: Callable[[dict], None] | None = None,
                  on_id_fix: Callable[[dict], None] | None = None,
                  clean: Callable[[Plan], Plan] | None = None) -> list[Attempt]:
    """Planifie, puis replanifie une fois si le plan est refusé ; renvoie chaque essai.

    Dans l'ordre : `clean` (filtres inventés retirés), retrait des étapes dont l'outil n'est pas
    permis pour l'intention, plan restant bien formé, dates reprises de l'intention, numéro
    d'enregistrement repris de la demande, plafonds de longueur et de répétition, puis `check` (valeurs inventées). Une répétition stricte est
    signalée au modèle au premier essai et retirée par le code à la replanification.
    Le dernier essai est celui qui compte.
    """
    attempts: list[Attempt] = []
    error = None
    for number in range(MAX_PLANNING_ATTEMPTS):
        proposed = make_plan(intent, raw_message, history, error=error, logger=logger)
        proposed = clean(proposed) if clean else proposed
        plan, dropped, error = enforce_policy(proposed, intent.intent, drop_repeated=number > 0)
        plan, corrections = impose_dates(plan, intent)
        for correction in corrections if on_date_fix else ():
            on_date_fix(correction)
        plan, corrections = impose_ids(plan, intent, user_text(raw_message, history))
        for correction in corrections if on_id_fix else ():
            on_id_fix(correction)
        error = (error or validate_plan(plan) or limits_error(plan, intent.intent)
                 or (check(plan) if check else None))
        attempts.append(Attempt(plan, error, dropped))
        if error is None:
            break
    return attempts


def plan_with_retry(intent: Intent, raw_message: str, history: list[dict], *,
                    logger: EventLogger | None = None,
                    check: Callable[[Plan], str | None] | None = None,
                    on_date_fix: Callable[[dict], None] | None = None,
                    on_id_fix: Callable[[dict], None] | None = None,
                    clean: Callable[[Plan], Plan] | None = None) -> Attempt:
    """Renvoie le dernier essai ; s'il reste refusé, son anomalie devient le message d'échec."""
    last = plan_attempts(intent, raw_message, history, logger=logger, check=check,
                         on_date_fix=on_date_fix, on_id_fix=on_id_fix, clean=clean)[-1]
    if last.error is None:
        return last
    return last._replace(error=f"Plan invalide après une replanification : {last.error}")


def _log_dropped(request_id: str, intent: Intent, dropped: tuple[Step, ...]) -> None:
    """Consigne au journal chaque étape retirée du plan retenu, avec la raison du retrait."""
    with session_scope() as db:
        for step in dropped:
            reason = drop_reason(step, intent.intent)
            payload = {"step_id": step.id, "tool": step.tool, "args": step.args, "reason": reason}
            if reason == REPEATED:
                payload["repeated"] = True
            log_event(db, request_id, "planner", "plan_step_dropped", payload)


def _log_fix(request_id: str, event: str, correction: dict) -> None:
    """Consigne au journal une date ou un identifiant du plan remplacé par le code."""
    with session_scope() as db:
        log_event(db, request_id, "planner", event, correction)


def _grounding_error(plan: Plan, state: AgentState) -> str | None:
    """Anomalie si le plan utilise une adresse, un identifiant ou un client inventé."""
    with session_scope() as db:
        return plan_grounding_error(plan, user_text(state["raw_message"], state["history"]),
                                    db, state["request_id"])


def _clean_filters(plan: Plan, state: AgentState) -> Plan:
    """Plan sans les filtres de liste que ni la demande ni la base ne justifient."""
    with session_scope() as db:
        return clean_task_filters(plan, user_text(state["raw_message"], state["history"]),
                                  db, state["request_id"])


def _clean_signatures(plan: Plan, request_id: str) -> Plan:
    """Plan dont les emails n'ont plus de signature vide (« [Votre Nom] ») ; chaque retrait est journalisé."""
    steps = []
    for step in plan.steps:
        args, removed = clean_signature(step.args) if step.tool == "email.draft" else (step.args, [])
        if removed:
            _log_fix(request_id, "email_signature_removed", {"step_id": step.id, "removed": removed})
        steps.append(step.model_copy(update={"args": args}))
    return plan.model_copy(update={"steps": steps})


def _is_sent(plan: Plan, step: Step) -> bool:
    """Vrai si une étape du plan envoie ce brouillon."""
    return any(other.tool == "email.send" and step.id in other.depends_on for other in plan.steps)


def unfilled_email_error(plan: Plan) -> str | None:
    """Anomalie si un email à envoyer contient un champ à compléter ; un simple brouillon est accepté."""
    for step in plan.steps:
        if step.tool != "email.draft" or not _is_sent(plan, step):
            continue
        fields = unfilled_fields(step.args.get("subject"), step.args.get("body"))
        if fields:
            return (f"étape {step.id} ({step.tool}) : champ à compléter dans l'email à envoyer "
                    f"({', '.join(fields)})")
    return None


def planner_node(state: AgentState) -> dict:
    """Nœud du graphe : remplit `plan`, ou `error` si aucun plan valide n'est obtenu."""
    request_id, intent = state["request_id"], state["intent"]
    try:
        plan, error, dropped = plan_with_retry(
            intent, state["raw_message"], state["history"],
            logger=llm_logger(request_id, "planner"),
            check=lambda plan: _grounding_error(plan, state) or unfilled_email_error(plan),
            on_date_fix=lambda correction: _log_fix(request_id, "plan_date_corrected", correction),
            on_id_fix=lambda correction: _log_fix(request_id, "plan_id_corrected", correction),
            clean=lambda plan: _clean_signatures(_clean_filters(plan, state), request_id))
    except (LLMOutputError, LLMUnavailableError) as exc:
        plan, error, dropped = Plan(steps=[], summary=""), f"Planification impossible : {exc}", ()
    _log_dropped(request_id, intent, dropped)
    plan_json = plan.model_dump(mode="json")
    with session_scope() as db:
        log_event(db, request_id, "planner", "plan_created", {"plan": plan_json, "error": error})
    update_request(request_id, status="planned", intent=intent.model_dump(mode="json"),
                   plan=plan_json)
    return {"plan": plan, "error": error}
