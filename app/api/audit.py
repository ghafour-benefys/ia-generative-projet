"""Routes de consultation du journal d'audit et de ses indicateurs (lecture seule)."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter
from sqlalchemy import select

from app.api.display import NOTICE_EVENTS, notice
from app.db.models import AuditLog
from app.db.session import session_scope
from app.indicators import compute_indicators

router = APIRouter(tags=["audit"])

ACTOR_LABELS = {"router": "Routeur", "clarifier": "Clarification", "planner": "Planificateur",
                "approval": "Validation", "summarizer": "Synthèse", "system": "Système",
                "email_agent": "Agent email", "report_agent": "Agent rapport"}
ACTOR_PREFIXES = {"tool": "Outil", "user": "Validateur"}
EVENT_LABELS = {
    "llm_call": "Appel au modèle", "llm_retry": "Sortie du modèle refusée, nouvel essai",
    "plan_created": "Plan créé", "approval_requested": "Validation demandée",
    "tool_called": "Outil exécuté", "tool_failed": "Outil en échec", "answer_sent": "Réponse envoyée",
    "invented_value_rejected": "Valeur rejetée", "invalid_value_rejected": "Valeur rejetée",
    "contact_resolved": "Destinataire retenu d'après le CRM",
    "plan_step_dropped": "Étape retirée du plan", "plan_date_corrected": "Date imposée par le code",
    "plan_id_corrected": "Identifiant imposé par le code",
    "email_signature_removed": "Signature vide retirée de l'email",
    "notification_sent": "Avis envoyé", "notification_failed": "Avis non envoyé",
}
DECISIONS = {"approved": ("Approbation", "approbation"),
             "edited": ("Approbation après modification", "approbation"),
             "rejected": ("Refus", "refus"), "expired": ("Validation expirée", "refus")}
SECURITY = {"invented_value_rejected": "valeur_rejetee", "invalid_value_rejected": "valeur_rejetee",
            "plan_step_dropped": "etape_retiree"}
REFUSED_PLAN = ("Plan refusé par le code", "plan_refuse")
MAX_ERROR = 160


def _plan_summary(payload: dict) -> str:
    """Résumé d'un plan : son anomalie, sinon ses outils dans l'ordre."""
    steps = payload["plan"]["steps"]
    return payload.get("error") or f"{len(steps)} étape(s) : {', '.join(s['tool'] for s in steps)}"


def _decision_summary(payload: dict) -> str:
    """Résumé d'une décision humaine : étape, décision, commentaire."""
    comment = f" — {payload['comment']}" if payload.get("comment") else ""
    label = DECISIONS.get(payload["decision"], (payload["decision"],))[0]
    return f"Étape {payload['step_id']} : {label.lower()}{comment}"


SUMMARIES: dict[str, Callable[[dict], str]] = {
    "llm_call": lambda p: f"Schéma {p['schema']}, essai {p['attempt']}",
    "llm_retry": lambda p: f"Schéma {p['schema']}, essai {p['attempt']} : {p['error'][:MAX_ERROR]}",
    "plan_created": _plan_summary,
    "approval_requested": lambda p: f"Étape {p['step_id']} : {p['tool']}",
    "approval_decided": _decision_summary,
    "tool_called": lambda p: f"Étape {p['step_id']}",
    "tool_failed": lambda p: f"Étape {p['step_id']} : {p['error']}",
    "notification_sent": lambda p: p["service"].capitalize(),
    "notification_failed": lambda p: p["error"],
    "answer_sent": lambda p: p.get("question") or p.get("answer") or "",
}


def actor_label(actor: str) -> str:
    """Nom lisible de l'acteur : agent, outil, validateur ou système."""
    prefix, _, name = actor.partition(":")
    if name and prefix in ACTOR_PREFIXES:
        return f"{ACTOR_PREFIXES[prefix]} {name}"
    return ACTOR_LABELS.get(actor, actor)


def _summary(event: str, payload: dict) -> str:
    """Une phrase sur l'événement ; vide si son contenu n'a pas la forme attendue."""
    try:
        if event in NOTICE_EVENTS:
            return notice(event, payload)["text"]
        return SUMMARIES[event](payload) if event in SUMMARIES else ""
    except (KeyError, TypeError):
        return ""


def event_view(row: AuditLog) -> dict:
    """Un événement tel que l'écran le montre : libellé, acteur, résumé, marque de sécurité."""
    payload = row.payload or {}
    label, security = EVENT_LABELS.get(row.event, row.event), SECURITY.get(row.event)
    if row.event == "approval_decided":
        label, security = DECISIONS.get(payload.get("decision"), (label, None))
    if row.event == "plan_created" and payload.get("error"):
        label, security = REFUSED_PLAN
    return {"id": row.id, "ts": row.ts.isoformat(), "actor": row.actor, "event": row.event,
            "payload": row.payload, "duration_ms": row.duration_ms, "label": label,
            "actor_label": actor_label(row.actor), "security": security,
            "summary": _summary(row.event, payload)}


@router.get("/audit")
def get_audit(request_id: str) -> list[dict]:
    """Chronologie des événements d'une demande."""
    with session_scope() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.request_id == request_id)
                          .order_by(AuditLog.id)).all()
        return [event_view(row) for row in rows]


@router.get("/indicators")
def get_indicators() -> dict:
    """Indicateurs sur toutes les demandes, calculés à partir du journal."""
    with session_scope() as db:
        return compute_indicators(db)
