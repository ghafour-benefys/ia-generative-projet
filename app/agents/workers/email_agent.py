"""Agent email : rédige le brouillon si besoin, puis envoie si approuvé."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents.workers import ToolNotAllowedError, describe_tools, run_step
from app.db.audit import llm_logger, log_event
from app.llm import LLMOutputError, LLMUnavailableError, call_structured
from app.placeholders import find_placeholders, strip_signature
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import EmailContent, Plan, Risk, Step
from app.state import AgentState
from app.tools.base import ToolExecutionError

ALLOWED_TOOLS = ("email.",)


def feeds_sensitive_step(plan: Plan, step: Step) -> bool:
    """Vrai si l'étape, ou une étape qui en dépend, est soumise à approbation."""
    return step.risk is Risk.HIGH or any(
        other.risk is Risk.HIGH and step.id in other.depends_on for other in plan.steps)


def write_email(state: AgentState, args: dict, db: Session) -> EmailContent:
    """Fait rédiger l'objet et le corps par le LLM."""
    intent = state["intent"]
    context = {"to": args.get("to"), "subject": args.get("subject"),
               "description": intent.entities.description if intent else None}
    user = f"{wrap_context(context)}\n{format_history(state['raw_message'], state['history'])}"
    system = load_prompt("email_agent", outils=describe_tools(ALLOWED_TOOLS))
    return call_structured(system, user, EmailContent,
                           logger=llm_logger(state["request_id"], "email_agent", db))


def clean_signature(args: dict) -> tuple[dict, list[str]]:
    """Arguments d'un brouillon sans sa signature vide, et la liste des champs retirés."""
    body = args.get("body")
    cleaned = strip_signature(body) if isinstance(body, str) else body
    if cleaned == body:
        return args, []
    return {**args, "body": cleaned}, find_placeholders(body[len(cleaned):])


def complete_draft(state: AgentState, step: Step, args: dict, db: Session) -> dict:
    """Complète un brouillon sans objet ou sans corps, hors action déjà validée."""
    if step.tool != "email.draft" or (args.get("subject") and args.get("body")):
        return args
    if feeds_sensitive_step(state["plan"], step):
        raise ToolNotAllowedError(
            "Le contenu de l'email doit être complet avant la validation humaine")
    try:
        content = write_email(state, args, db)
    except (LLMOutputError, LLMUnavailableError) as exc:
        raise ToolExecutionError(f"Rédaction de l'email impossible : {exc}") from exc
    completed, removed = clean_signature({**args, "subject": args.get("subject") or content.subject,
                                          "body": args.get("body") or content.body})
    if removed:
        log_event(db, state["request_id"], "email_agent", "email_signature_removed",
                  {"step_id": step.id, "removed": removed})
    return completed


def email_agent_node(state: AgentState) -> dict:
    """Exécute l'étape courante avec les seuls outils `email.*`."""
    return run_step(state, ALLOWED_TOOLS, prepare=complete_draft)
