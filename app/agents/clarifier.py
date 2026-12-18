"""Agent clarificateur : une seule question courte quand une information manque."""
from __future__ import annotations

from app.db.audit import llm_logger
from app.llm import EventLogger, LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import ClarificationQuestion, Intent

FIELD_LABELS = {
    "title": "l'intitulé de la tâche", "description": "le contenu ou l'objet de la demande",
    "recipient_email": "l'adresse email du destinataire", "record_type": "le type d'enregistrement",
    "record_id": "l'identifiant de l'enregistrement", "fields_to_update": "les champs à modifier",
    "report_type": "le type de rapport (ventes, taches ou activite)",
    "period_start": "la date de début", "period_end": "la date de fin",
}


def fallback_question(intent: Intent | None) -> str:
    """Question déterministe utilisée si le LLM ne produit rien d'exploitable."""
    if intent is None or not intent.missing_fields:
        return "Je n'ai pas compris votre demande. Pouvez-vous la reformuler ?"
    labels = [FIELD_LABELS.get(name, name) for name in intent.missing_fields]
    return f"Pouvez-vous préciser {', '.join(labels)} ?"


def ask_question(raw_message: str, history: list[dict], intent: Intent | None, *,
                 logger: EventLogger | None = None) -> str:
    """Formule la question de clarification."""
    context = {"intent": intent.intent.value if intent else None,
               "missing_fields": intent.missing_fields if intent else []}
    user = f"{wrap_context(context)}\n{format_history(raw_message, history)}"
    try:
        answer = call_structured(load_prompt("clarifier"), user, ClarificationQuestion, logger=logger)
    except (LLMOutputError, LLMUnavailableError):
        return fallback_question(intent)
    return answer.question
