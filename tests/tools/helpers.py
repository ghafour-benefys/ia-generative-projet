"""Aides communes aux tests d'outils."""
from sqlalchemy import select

from app.db.models import Approval, AuditLog, Request
from app.tools.base import args_hash


def audit_events(db, actor=None):
    """Liste (acteur, événement) des lignes d'audit."""
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    return [(r.actor, r.event) for r in rows if actor is None or r.actor == actor]


def make_request(db, request_id="req-1"):
    """Crée une demande minimale."""
    db.add(Request(id=request_id, channel="chat", user_id="u1", raw_message="m", status="received"))
    db.flush()
    return request_id


def approve(db, request_id, step_id, tool, args, status="approved"):
    """Crée une approbation avec l'empreinte des arguments."""
    row = Approval(request_id=request_id, step_id=step_id, tool=tool, args=args,
                   args_hash=args_hash(args), status=status)
    db.add(row)
    db.flush()
    return row
