"""Aides communes aux tests du graphe."""
from sqlalchemy import select

from app.db.models import AuditLog, Request
from app.db.requests import create_request
from app.db.session import init_db, session_scope
from app.graph import start_request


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
