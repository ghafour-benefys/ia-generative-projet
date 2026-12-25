"""Agent synthétiseur : résumé final et statut de la demande."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.audit import llm_logger, log_event
from app.db.models import AuditLog
from app.db.requests import update_request
from app.db.session import session_scope
from app.llm import TRUNCATED, UNAVAILABLE, LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import FinalAnswer, Intent, IntentType, Plan, Step
from app.state import AgentState
from app.tools.email import unfilled_note

CAPABILITIES = ("Je sais créer des tâches, mettre à jour des enregistrements, préparer ou envoyer "
                "des emails, générer des rapports et faire des recherches.")
OUT_OF_SCOPE_ANSWER = f"Je ne peux pas traiter cette demande. {CAPABILITIES}"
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
        return OUT_OF_SCOPE_ANSWER
    lines = [f"{step.tool} : {STATUS_LABELS.get(step.status, step.status)}" for step in plan.steps]
    return "Bilan de votre demande — " + " ; ".join(lines) + "."


def _done_sentence(step: Step) -> str | None:
    """Phrase décrivant une étape réussie, d'après le résultat réel de l'outil."""
    result = step.result or {}
    sentences = {
        "tasks.create": lambda: (f"La tâche « {result['title']} » a été créée (n° {result['task_id']})"
                                 + (f", pour {result['assignee']}" if result.get("assignee") else "")
                                 + (f", échéance le {result['due_date']}" if result.get("due_date") else "")
                                 + "."),
        "tasks.list": lambda: f"{result['count']} tâche(s) trouvée(s).",
        "tasks.update": lambda: f"La tâche n° {result['task_id']} a été mise à jour.",
        "crm.search": lambda: f"{result['count']} enregistrement(s) trouvé(s).",
        "crm.update": lambda: f"L'enregistrement n° {result['record_id']} a été mis à jour.",
        "email.draft": lambda: (f"Le brouillon de l'email pour {result['to']} a été enregistré "
                                f"(n° {result['draft_id']}). Il n'a pas été envoyé.{unfilled_note(result)}"),
        "reports.generate": lambda: (f"Le rapport n° {result['report_id']} a été généré "
                                     f"({result['file_path']})."),
    }
    try:
        return sentences[step.tool]()
    except KeyError:
        return None


def template_answer(plan: Plan | None, error: str | None) -> str | None:
    """Résumé sans appel au LLM pour un plan d'une seule étape ; `None` si non applicable."""
    if error or plan is None or len(plan.steps) != 1:
        return None
    step = plan.steps[0]
    if step.status == "done":
        return _done_sentence(step)
    if step.status == "rejected":
        return (f"L'action « {step.tool} » a été refusée par le validateur : "
                "rien n'a été modifié ni envoyé.")
    if step.status == "failed":
        detail = (step.result or {}).get("error", "erreur inconnue")
        return f"L'action « {step.tool} » a échoué : {detail}"
    return None


def out_of_scope(intent: Intent | None, error: str | None) -> bool:
    """Vrai pour une demande classée hors périmètre : la réponse est fixe, sans appel au LLM."""
    return error is None and intent is not None and intent.intent is IntentType.OTHER


def model_failed(error: str | None) -> bool:
    """Vrai si la demande a échoué par la faute du modèle (pas de réponse, génération sans fin).

    Le résumé est alors écrit par le code : on ne rappelle pas un modèle qui vient d'échouer.
    """
    return bool(error) and (UNAVAILABLE in error or TRUNCATED in error)


def _notice(event: str, payload: dict) -> str:
    """Phrase ajoutée au résumé pour une décision prise par le code."""
    if event == "plan_step_dropped":
        return (f"Une étape proposée n'a pas été réalisée : « {payload['tool']} » a été retirée du "
                "plan, car cette action ne fait pas partie de ce type de demande.")
    company = f" ({payload['company']})" if payload.get("company") else ""
    return (f"Destinataire retenu d'après le CRM : {payload['name']}{company}, "
            f"{payload['email']}.")


def code_notices(db: Session, request_id: str) -> list[str]:
    """Mentions à ajouter au résumé : étapes retirées du plan, contact choisi dans le CRM.

    Une étape répétée puis retirée n'est pas mentionnée : rien de ce qui était demandé ne manque.
    """
    rows = db.scalars(select(AuditLog).where(
        AuditLog.request_id == request_id,
        AuditLog.event.in_(("plan_step_dropped", "contact_resolved"))).order_by(AuditLog.id)).all()
    contacts = [row for row in rows if row.event == "contact_resolved"][-1:]
    dropped = [row for row in rows if row.event == "plan_step_dropped"
               and not row.payload.get("repeated")]
    return [_notice(row.event, row.payload) for row in contacts + dropped]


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
    answer = OUT_OF_SCOPE_ANSWER if out_of_scope(state["intent"], error) else template_answer(plan, error)
    if answer is None and model_failed(error):
        answer = fallback_answer(plan, error)
    try:
        answer = answer or call_structured(load_prompt("summarizer"), user, FinalAnswer,
                                           logger=llm_logger(request_id, "summarizer")).answer
    except (LLMOutputError, LLMUnavailableError):
        answer = fallback_answer(plan, error)
    status = final_status(plan, error)
    with session_scope() as db:
        answer = " ".join([answer, *code_notices(db, request_id)])
        log_event(db, request_id, "summarizer", "answer_sent", {"answer": answer, "status": status})
    intent = state["intent"]
    update_request(request_id, status=status, final_answer=answer,
                   intent=intent.model_dump(mode="json") if intent else None)
    return {"final_answer": answer}
