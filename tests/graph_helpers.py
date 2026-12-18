"""Aides communes aux tests du graphe."""
from sqlalchemy import select

from app.db.models import AuditLog, Request
from app.db.requests import create_request
from app.db.session import init_db, session_scope
from app.agents.approval import decide, has_pending
from app.db.models import Approval
from app.graph import resume_request, start_request
from app.schemas import ApprovalDecision


def submit(message, channel="chat", user_id="u1"):
    """Crée une demande et exécute le graphe jusqu'à la fin ou une pause."""
    init_db()
    request_id = create_request(message, channel, user_id)
    start_request(request_id)
    return request_id


def request_row(request_id):
    """Relit la ligne `requests`."""
    with session_scope() as db:
        return db.get(Request, request_id)


def events(request_id):
    """Liste (acteur, événement) du journal d'une demande."""
    with session_scope() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.request_id == request_id)
                          .order_by(AuditLog.id)).all()
        return [(row.actor, row.event) for row in rows]


def step_statuses(request_id):
    """Statut de chaque étape du plan enregistré."""
    return {step["id"]: step["status"] for step in request_row(request_id).plan["steps"]}


def approvals(request_id):
    """Approbations d'une demande, dans l'ordre de création."""
    with session_scope() as db:
        return db.scalars(select(Approval).where(Approval.request_id == request_id)
                          .order_by(Approval.id)).all()


def decide_step(request_id, step_id, decision, edited_args=None, comment=None):
    """Décide une approbation puis reprend le graphe si plus rien n'est en attente."""
    target = next(a for a in approvals(request_id) if a.step_id == step_id)
    with session_scope() as db:
        decide(db, target.id, ApprovalDecision(step_id=step_id, decision=decision,
                                               edited_args=edited_args, comment=comment), "valideur")
        pending = has_pending(db, request_id)
    if not pending:
        resume_request(request_id, "decided")
