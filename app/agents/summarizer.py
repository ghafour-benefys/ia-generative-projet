"""Agent synthétiseur : résumé final et statut de la demande."""
from __future__ import annotations

from app.db.audit import llm_logger, log_event
from app.db.requests import update_request
from app.db.session import session_scope
from app.llm import LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import FinalAnswer, Plan
from app.state import AgentState

CAPABILITIES = ("Je sais créer des tâches, mettre à jour des enregistrements, préparer ou envoyer "
                "des emails, générer des rapports et faire des recherches.")
STATUS_LABELS = {"done": "fait", "rejected": "refusé", "failed": "échec", "pending": "non exécuté",
                 "approved": "non exécuté"}


def final_status(plan: Plan | None, error: str | None) -> str:
    """Statut final : `failed`, `rejected` ou `done`."""
    statuses = [step.status for step in plan.steps] if plan else []
    if error:
        return "failed"
    if statuses and all(status == "rejected" for status in statuses):
        return "rejected"
    if "failed" in statuses and "done" not in statuses:
        return "failed"
    return "done"


def fallback_answer(plan: Plan | None, error: str | None) -> str:
    """Résumé déterministe utilisé si le LLM ne produit rien d'exploitable."""
    if error:
        return f"Votre demande n'a pas abouti : {error}"
    if plan is None or not plan.steps:
        return f"Je ne peux pas traiter cette demande. {CAPABILITIES}"
    lines = [f"{step.tool} : {STATUS_LABELS.get(step.status, step.status)}" for step in plan.steps]
    return "Bilan de votre demande — " + " ; ".join(lines) + "."


def _context(state: AgentState) -> dict:
    """Contexte de confiance transmis au LLM."""
    plan, intent = state["plan"], state["intent"]
    steps = [{"id": s.id, "tool": s.tool, "status": s.status, "result": s.result}
             for s in plan.steps] if plan else []
    return {"intent": intent.intent.value if intent else None, "steps": steps,
            "error": state["error"]}


def summarizer_node(state: AgentState) -> dict:
    """Nœud du graphe : rédige `final_answer` et clôt la demande."""
    request_id, plan, error = state["request_id"], state["plan"], state["error"]
    user = f"{wrap_context(_context(state))}\n{format_history(state['raw_message'], state['history'])}"
    try:
        answer = call_structured(load_prompt("summarizer"), user, FinalAnswer,
                                 logger=llm_logger(request_id, "summarizer")).answer
    except (LLMOutputError, LLMUnavailableError):
        answer = fallback_answer(plan, error)
    status = final_status(plan, error)
    with session_scope() as db:
        log_event(db, request_id, "summarizer", "answer_sent", {"answer": answer, "status": status})
    intent = state["intent"]
    update_request(request_id, status=status, final_answer=answer,
                   intent=intent.model_dump(mode="json") if intent else None)
    return {"final_answer": answer}
