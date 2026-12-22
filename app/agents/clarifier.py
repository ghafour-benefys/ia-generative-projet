"""Agent clarificateur : une seule question courte quand une information manque."""
from __future__ import annotations

from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.db.audit import llm_logger, log_event
from app.db.models import EmailDraft
from app.db.requests import update_request
from app.db.session import session_scope
from app.llm import EventLogger, LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import ClarificationQuestion, Intent
from app.state import AgentState

FIELD_LABELS = {
    "title": "l'intitulé de la tâche", "description": "le contenu ou l'objet de la demande",
    "recipient_email": "l'adresse email du destinataire", "record_type": "le type d'enregistrement",
    "record_id": "l'identifiant de l'enregistrement", "fields_to_update": "les champs à modifier",
    "report_type": "le type de rapport (ventes, taches ou activite)",
    "period_start": "la date de début", "period_end": "la date de fin",
    "due_date": "la date d'échéance (une date précise)",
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


def clarifier_node(state: AgentState) -> dict:
    """Nœud du graphe : pose la question, puis attend la réponse de l'utilisateur.

    Premier passage : la question est rédigée et ajoutée à l'historique.
    Second passage : `interrupt` met le graphe en pause jusqu'à la réponse.
    """
    history, request_id = state["history"], state["request_id"]
    if not awaiting_answer(state):
        question = ask_question(state["raw_message"], history, state["intent"],
                                logger=llm_logger(request_id, "clarifier"))
        with session_scope() as db:
            draft_id = _draft_reply(db, state, question) if state["channel"] == "email" else None
            log_event(db, request_id, "clarifier", "answer_sent",
                      {"question": question, "draft_id": draft_id})
        update_request(request_id, status="clarifying")
        return {"history": history + [{"role": "assistant", "content": question}]}
    answer = interrupt({"type": "clarification", "question": history[-1]["content"]})
    update_request(request_id, status="received")
    return {"history": history + [{"role": "user", "content": str(answer)}]}


def _draft_reply(db: Session, state: AgentState, question: str) -> int:
    """Canal email : la question part en brouillon de réponse à l'expéditeur."""
    draft = EmailDraft(to_address=state["user_id"], subject="Précision nécessaire pour votre demande",
                       body=question, request_id=state["request_id"])
    db.add(draft)
    db.flush()
    return draft.id


def awaiting_answer(state: AgentState) -> bool:
    """Vrai si la dernière entrée de l'historique est une question sans réponse."""
    history = state["history"]
    return bool(history) and history[-1]["role"] == "assistant"


def route_after_clarifier(state: AgentState) -> str:
    """Reste sur le clarificateur tant que la réponse est attendue, puis retourne au routeur."""
    return "clarifier" if awaiting_answer(state) else "router"
