"""Agent routeur : intention, entités et champs manquants."""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.agents.grounding import ground_intent, user_text
from app.agents.validation import resolve_recipient, validate_intent
from app.config import get_settings
from app.db.audit import llm_logger
from app.dates import apply_dates
from app.db.session import session_scope
from app.llm import EventLogger, LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt
from app.schemas import Intent, IntentType, compute_missing_fields
from app.state import AgentState

MAX_QUESTIONS = 3


def detect_intent(raw_message: str, history: list[dict], *, today: date | None = None,
                  logger: EventLogger | None = None) -> Intent:
    """Interroge le LLM ; le code calcule ensuite les dates et les champs manquants."""
    day = today or date.today()
    system = load_prompt("router", today=day)
    intent = call_structured(system, format_history(raw_message, history), Intent, logger=logger)
    missing = compute_missing_fields(intent.intent, intent.entities)
    return apply_dates(intent.model_copy(update={"missing_fields": missing}),
                       user_text(raw_message, history), day)


def check_intent(intent: Intent, text: str, db: Session, request_id: str | None = None) -> Intent:
    """Contrôles du code sur la sortie du routeur.

    Dans l'ordre : valeurs invalides, valeurs inventées, puis recherche dans le CRM du
    destinataire d'un email sans adresse. `text` est tout ce que l'utilisateur a écrit.
    Les champs manquants sont recalculés.
    """
    checked = ground_intent(validate_intent(intent, db, request_id), text, db, request_id)
    checked = resolve_recipient(checked, text, db, request_id)
    missing = compute_missing_fields(checked.intent, checked.entities)
    return checked.model_copy(update={"missing_fields": missing})


def needs_clarification(intent: Intent | None) -> bool:
    """Vrai si la demande est incomprise, incomplète ou trop incertaine."""
    if intent is None:
        return True
    if intent.intent is IntentType.OTHER:
        return False
    return bool(intent.missing_fields) or intent.confidence < get_settings().confidence_threshold


def questions_asked(history: list[dict]) -> int:
    """Nombre de questions de clarification déjà posées."""
    return sum(1 for entry in history if entry["role"] == "assistant")


def router_node(state: AgentState) -> dict:
    """Nœud du graphe : remplit `intent`, ou `error` si l'on ne peut pas continuer."""
    logger = llm_logger(state["request_id"], "router")
    try:
        intent = detect_intent(state["raw_message"], state["history"], logger=logger)
    except LLMOutputError:
        intent = None
    except LLMUnavailableError as exc:
        return {"intent": None, "error": f"Le modèle local est indisponible : {exc}"}
    if intent is not None:
        with session_scope() as db:
            intent = check_intent(intent, user_text(state["raw_message"], state["history"]),
                                  db, state["request_id"])
    if needs_clarification(intent) and questions_asked(state["history"]) >= MAX_QUESTIONS:
        return {"intent": intent, "error": "Demande abandonnée : informations toujours "
                f"insuffisantes après {MAX_QUESTIONS} questions de clarification."}
    return {"intent": intent, "error": None}


def route_after_router(state: AgentState) -> str:
    """Choisit le nœud suivant selon les arêtes de la section 7.3."""
    intent = state["intent"]
    if state["error"]:
        return "summarizer"
    if intent is not None and intent.intent is IntentType.OTHER:
        return "summarizer"
    if needs_clarification(intent):
        return "clarifier"
    return "planner"
