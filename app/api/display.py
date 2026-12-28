"""Présentation d'une demande pour l'écran : actions en clair, confirmations, avancement.

Ce module ne décide rien : il décrit ce que le graphe a déjà enregistré (plan, résultats des
outils, validations, journal d'audit). Les agents, les outils et les règles de risque ne le
connaissent pas ; `final_answer` reste tel que le synthétiseur l'a écrit.
"""
from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.router import needs_clarification
from app.api.approvals import ACTIONS as SENSITIVE_ACTIONS
from app.api.approvals import changed_fields, describe
from app.db.models import Approval, AuditLog, Request
from app.graph import get_state_values
from app.tools.email import unfilled_note

FINAL_STATUSES = ("done", "rejected", "failed")
UNSETTLED = ("pending", "approved")
ACTIONS = {
    **SENSITIVE_ACTIONS,
    "tasks.create": "Créer la tâche « {title} »",
    "tasks.list": "Lister les tâches",
    "crm.search": "Rechercher « {query} » dans le CRM",
    "crm.get": "Lire l'enregistrement {record_type} n° {record_id}",
    "reports.generate": "Générer le rapport « {report_type} » du {period_start} au {period_end}",
}
ASSIGNEE_WORDS = {"tasks.create": "pour", "tasks.list": "de"}
STATE_LABELS = {"pending": "en attente", "approved": "approuvée", "rejected": "refusée",
                "done": "faite", "failed": "en échec"}
STAGES = (("analyse", "Analyse de la demande"), ("plan", "Préparation du plan"),
          ("execution", "Exécution"), ("reponse", "Rédaction de la réponse"))
QUESTION_STAGE = "Préparation d'une question"
NOTICE_EVENTS = ("plan_step_dropped", "invented_value_rejected", "invalid_value_rejected",
                 "plan_date_corrected", "plan_id_corrected", "email_signature_removed", "contact_resolved")
ANSWER_NOTICES = ("etape_retiree", "contact_retenu")
MAX_LISTED = 10


class _Labels(dict):
    """Valeurs d'un libellé ; une valeur absente s'affiche « ? »."""

    def __missing__(self, key: str) -> str:
        return "?"


def _email_args(step: dict, steps: list[dict]) -> dict:
    """Destinataire, objet et corps de l'email d'une étape (brouillon dont elle dépend)."""
    if step["tool"] == "email.draft":
        return dict(step["args"])
    drafts = [s for s in steps if s["id"] in step.get("depends_on", [])
              and s["tool"] == "email.draft"]
    return dict(drafts[0]["args"]) if drafts else {}


def step_action(step: dict, steps: list[dict]) -> str:
    """Action d'une étape en langage clair."""
    labels = _Labels({**_email_args(step, steps), **step["args"]})
    action = ACTIONS.get(step["tool"], step["tool"]).format_map(labels)
    assignee = step["args"].get("assignee")
    if assignee and step["tool"] in ASSIGNEE_WORDS:
        action += f" {ASSIGNEE_WORDS[step['tool']]} {assignee}"
    return action


def _changes(before: dict, after: dict) -> str:
    """Champs modifiés, sous la forme « statut actif → inactif »."""
    changed = [f"{change['field']} {change['before']} → {change['after']}"
               for change in changed_fields(before, after)]
    return ", ".join(changed) or "aucune valeur modifiée"


def _listed(count: int, noun: str, items: list[str]) -> str:
    """Nombre de résultats suivi des premiers d'entre eux."""
    more = f" ; … ({count - MAX_LISTED} de plus)" if count > MAX_LISTED else ""
    listing = f" : {' ; '.join(items[:MAX_LISTED])}{more}" if items else ""
    return f"{count} {noun}{listing}."


def _task_line(task: dict) -> str:
    """Une tâche dans une liste de résultats."""
    details = [task.get("assignee"), task.get("due_date") and f"échéance {task['due_date']}",
               task.get("status")]
    return f"n° {task['task_id']} « {task['title']} » ({', '.join(d for d in details if d)})"


def _contact_line(contact: dict) -> str:
    """Un contact dans une liste de résultats."""
    details = [contact.get("company"), contact.get("status")]
    return f"n° {contact['record_id']} {contact['name']} ({', '.join(d for d in details if d)})"


def _task_created(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'une tâche créée."""
    assignee = f", pour {result['assignee']}" if result.get("assignee") else ""
    due = f", échéance le {result['due_date']}" if result.get("due_date") else ""
    return f"Tâche n° {result['task_id']} créée : « {result['title']} »{assignee}{due}."


def _task_updated(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'une tâche modifiée, avec les valeurs avant et après."""
    before = result["before"]
    return (f"Tâche n° {result['task_id']} (« {before['title']} ») : "
            f"{_changes(before, result['after'])}.")


def _task_deleted(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'une tâche supprimée."""
    deleted = result["deleted"]
    return f"Tâche n° {deleted['task_id']} supprimée : « {deleted['title']} »."


def _tasks_listed(result: dict, step: dict, steps: list[dict]) -> str:
    """Tâches trouvées."""
    return _listed(result["count"], "tâche(s) trouvée(s)",
                   [_task_line(task) for task in result["tasks"]])


def _record_type(step: dict) -> str:
    """Type d'enregistrement de l'étape, avec une majuscule (« Contact »)."""
    return str(step["args"].get("record_type") or "enregistrement").capitalize()


def _records_found(result: dict, step: dict, steps: list[dict]) -> str:
    """Enregistrements trouvés."""
    return _listed(result["count"], "enregistrement(s) trouvé(s)",
                   [_contact_line(contact) for contact in result["results"]])


def _record_read(result: dict, step: dict, steps: list[dict]) -> str:
    """Enregistrement lu."""
    return (f"{_record_type(step)} n° {result['record_id']} : {result['name']}, {result['email']}, "
            f"{result['company']}, statut {result['status']}.")


def _record_updated(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'un enregistrement modifié, avec les valeurs avant et après."""
    before = result["before"]
    return (f"{_record_type(step)} n° {result['record_id']} ({before['name']}) : "
            f"{_changes(before, result['after'])}.")


def _record_deleted(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'un enregistrement supprimé."""
    deleted = result["deleted"]
    return (f"{_record_type(step)} n° {deleted['record_id']} supprimé : {deleted['name']} "
            f"({deleted['company']}).")


def _sent_after(step: dict, steps: list[dict]) -> bool:
    """Vrai si le brouillon de cette étape a ensuite été envoyé."""
    return any(other["tool"] == "email.send" and other["status"] == "done"
               and step["id"] in other.get("depends_on", []) for other in steps)


def _email_drafted(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'un brouillon enregistré."""
    not_sent = "" if _sent_after(step, steps) else " Il n'a pas été envoyé."
    return (f"Brouillon n° {result['draft_id']} enregistré pour {result['to']}, "
            f"objet « {result['subject']} ».{not_sent}{unfilled_note(result)}")


def _email_sent(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'un envoi ; la mention « simulation » disparaît si le message est réellement parti."""
    subject = _email_args(step, steps).get("subject")
    about = f", objet « {subject} »" if subject else ""
    simulated = "" if result.get("external_id") else " (simulation)"
    return f"Email envoyé{simulated} à {result['to']}{about}."


def _report_generated(result: dict, step: dict, steps: list[dict]) -> str:
    """Confirmation d'un rapport généré : type, période et fichier."""
    args = step["args"]
    return (f"Rapport n° {result['report_id']} généré : {args.get('report_type')}, "
            f"du {args.get('period_start')} au {args.get('period_end')} ({result['file_path']}).")


Confirmation = Callable[[dict, dict, list[dict]], str]
CONFIRMATIONS: dict[str, Confirmation] = {
    "tasks.create": _task_created, "tasks.update": _task_updated, "tasks.delete": _task_deleted,
    "tasks.list": _tasks_listed, "crm.search": _records_found, "crm.get": _record_read,
    "crm.update": _record_updated, "crm.delete": _record_deleted,
    "email.draft": _email_drafted, "email.send": _email_sent,
    "reports.generate": _report_generated,
}


def _confirmation(step: dict, steps: list[dict]) -> str:
    """Détail d'une étape faite ; un résultat de forme inattendue donne une phrase neutre."""
    try:
        return CONFIRMATIONS[step["tool"]](step["result"] or {}, step, steps)
    except (KeyError, TypeError):
        return f"{step_action(step, steps)} — fait."


def step_detail(step: dict, steps: list[dict]) -> str | None:
    """Ce qu'une étape a produit : confirmation, refus ou échec ; rien tant qu'elle attend."""
    error = (step["result"] or {}).get("error", "motif inconnu")
    if step["status"] == "done":
        return _confirmation(step, steps)
    if step["status"] == "rejected":
        return (f"{step_action(step, steps)} — refusée ({error}) : "
                "rien n'a été modifié ni envoyé.")
    if step["status"] == "failed":
        return f"{step_action(step, steps)} — en échec : {error}"
    return None


def step_reason(step: dict) -> str | None:
    """Motif d'un refus ou d'un échec, seul ; rien pour une étape faite ou en attente."""
    if step["status"] not in ("rejected", "failed"):
        return None
    return (step["result"] or {}).get("error", "motif inconnu")


def _approvals(db: Session, request_id: str) -> dict[int, Approval]:
    """Dernière validation de chaque étape de la demande."""
    rows = db.scalars(select(Approval).where(Approval.request_id == request_id)
                      .order_by(Approval.id))
    return {row.step_id: row for row in rows}


def _decision(approval: Approval | None) -> dict | None:
    """Décision prise sur une étape, s'il y en a une."""
    if approval is None or approval.status == "pending":
        return None
    return {"status": approval.status, "decided_by": approval.decided_by,
            "comment": approval.comment}


def _step_view(step: dict, steps: list[dict], approval: Approval | None) -> dict:
    """Une étape du plan telle que l'écran la montre."""
    awaited = step["status"] == "pending" and approval is not None and approval.status == "pending"
    state = "en attente de validation" if awaited else STATE_LABELS.get(step["status"],
                                                                        step["status"])
    return {"id": step["id"], "tool": step["tool"], "action": step_action(step, steps),
            "risk": step.get("risk"), "state": state, "detail": step_detail(step, steps),
            "reason": step_reason(step), "approval": _decision(approval)}


def _dropped_view(payload: dict) -> dict:
    """Une étape proposée par le modèle puis retirée du plan par le code."""
    step = {"id": None, "tool": payload["tool"], "args": payload.get("args") or {}}
    return {"id": None, "tool": payload["tool"], "action": step_action(step, []), "risk": None,
            "state": "retirée", "detail": payload.get("reason"), "reason": payload.get("reason"),
            "approval": None}


def _events(db: Session, request_id: str) -> list[AuditLog]:
    """Journal de la demande, dans l'ordre."""
    return list(db.scalars(select(AuditLog).where(AuditLog.request_id == request_id)
                           .order_by(AuditLog.id)))


def _rejected_value(event: str, payload: dict) -> str:
    """Phrase pour une valeur que le code a refusée."""
    text = f"Valeur rejetée par le code : {payload['field']} = « {payload['value']} »"
    if event == "invented_value_rejected":
        where = f" (étape {payload['step_id']} du plan)" if payload.get("step_id") else ""
        return f"{text}, absente de la demande et de la base{where}."
    kept = f" ; valeur retenue : {payload['resolved_to']}" if payload.get("resolved_to") else ""
    return f"{text} — {payload.get('reason')}{kept}."


def notice(event: str, payload: dict) -> dict:
    """Décision prise par le code sur ce que le modèle a proposé, en une phrase."""
    if event == "plan_step_dropped":
        kind = "etape_repetee" if payload.get("repeated") else "etape_retiree"
        return {"kind": kind, "text": (
            f"Étape retirée par le code : {payload['tool']} — {payload.get('reason')}.")}
    if event in ("invented_value_rejected", "invalid_value_rejected"):
        return {"kind": "valeur_rejetee", "text": _rejected_value(event, payload)}
    if event == "plan_date_corrected":
        return {"kind": "date_corrigee", "text": (
            f"Date imposée par le code : {payload['arg']} de l'étape {payload['step_id']}, "
            f"{payload['from']} → {payload['to']}.")}
    if event == "plan_id_corrected":
        return {"kind": "identifiant_corrige", "text": (
            f"Identifiant imposé par le code : {payload['arg']} de l'étape {payload['step_id']}, "
            f"{payload['from'] or 'absent'} → {payload['to']}.")}
    if event == "email_signature_removed":
        return {"kind": "signature_retiree", "text": (
            f"Signature vide retirée de l'email par le code : {', '.join(payload['removed'])}.")}
    company = f" ({payload['company']})" if payload.get("company") else ""
    return {"kind": "contact_retenu", "text": (
        f"Destinataire retenu d'après le CRM : {payload['name']}{company}, {payload['email']}.")}


def _waiting(db: Session, approvals: dict[int, Approval]) -> list[dict]:
    """Actions qui attendent une décision humaine, décrites en clair."""
    return [{"approval_id": approval.id, "step_id": approval.step_id,
             "text": f"{describe(db, approval)['action']} — en attente de validation"}
            for approval in approvals.values() if approval.status == "pending"]


def _router_done(events: list[AuditLog]) -> bool:
    """Vrai si le routeur a répondu depuis la dernière question posée à l'utilisateur."""
    actors = [event.actor for event in events]
    last_question = max((i for i, actor in enumerate(actors) if actor == "clarifier"), default=-1)
    return "router" in actors[last_question + 1:]


def _stage(row: Request, events: list[AuditLog], steps: list[dict], waiting: list[dict]) -> str | None:
    """Étape de traitement en cours, ou rien si la demande attend quelqu'un ou est finie."""
    if row.status == "received":
        return "plan" if _router_done(events) else "analyse"
    if row.status in ("planned", "running") or (row.status == "awaiting_approval" and not waiting):
        settled = steps and all(step["status"] not in UNSETTLED for step in steps)
        return "reponse" if settled else "execution"
    return None


def _state_intent(request_id: str) -> object | None:
    """Intention sauvegardée par le graphe ; rien si l'état n'est pas lisible."""
    try:
        return get_state_values(request_id).get("intent")
    except Exception:  # noqa: BLE001 - l'affichage ne doit jamais faire échouer la route
        return None


def _progress(row: Request, stage: str | None) -> dict | None:
    """Liste des étapes de traitement avec leur état, et libellé de celle en cours."""
    if stage is None:
        return None
    keys = [key for key, _ in STAGES]
    states = ["fait"] * keys.index(stage) + ["en cours"] + ["à venir"] * len(keys)
    stages = [{"key": key, "label": label, "state": state}
              for (key, label), state in zip(STAGES, states)]
    intent = _state_intent(row.id) if stage == "plan" else None
    asking = intent is not None and needs_clarification(intent)
    return {"current": QUESTION_STAGE if asking else dict(STAGES)[stage], "stages": stages}


def _intent(row: Request) -> dict | None:
    """Intention de la demande : celle enregistrée, sinon celle que le graphe vient de produire."""
    if row.intent or row.status not in ("received", "clarifying"):
        return row.intent
    intent = _state_intent(row.id)
    return intent.model_dump(mode="json") if intent is not None else None


def _answer(row: Request, steps: list[dict], notices: list[dict]) -> str | None:
    """Texte de la réponse : le détail de chaque étape, sinon la phrase du synthétiseur."""
    if row.status not in FINAL_STATUSES:
        return None
    lines = [step["detail"] for step in steps if step["detail"] and step["state"] != "retirée"]
    if row.status == "failed" or not lines:
        return row.final_answer
    return "\n".join(lines + [n["text"] for n in notices if n["kind"] in ANSWER_NOTICES])


def build_display(db: Session, row: Request) -> dict:
    """Tout ce que l'écran affiche pour une demande, en plus de son état brut."""
    plan_steps = (row.plan or {}).get("steps", [])
    approvals = _approvals(db, row.id)
    events = _events(db, row.id)
    noted = [event for event in events if event.event in NOTICE_EVENTS]
    notices = [notice(event.event, event.payload or {}) for event in noted]
    dropped = [_dropped_view(event.payload) for event in noted if event.event == "plan_step_dropped"]
    steps = [_step_view(step, plan_steps, approvals.get(step["id"])) for step in plan_steps]
    waiting = _waiting(db, approvals) if row.status == "awaiting_approval" else []
    stage = _stage(row, events, plan_steps, waiting)
    return {"intent": _intent(row), "steps": steps + dropped, "notices": notices,
            "waiting": waiting, "progress": _progress(row, stage),
            "answer": _answer(row, steps, notices)}
