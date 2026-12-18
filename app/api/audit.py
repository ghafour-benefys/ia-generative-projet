"""Route de consultation du journal d'audit (lecture seule)."""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.db.models import AuditLog
from app.db.session import session_scope

router = APIRouter(tags=["audit"])


@router.get("/audit")
def get_audit(request_id: str) -> list[dict]:
    """Chronologie des événements d'une demande."""
    with session_scope() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.request_id == request_id)
                          .order_by(AuditLog.id)).all()
        return [{"id": row.id, "ts": row.ts.isoformat(), "actor": row.actor, "event": row.event,
                 "payload": row.payload, "duration_ms": row.duration_ms} for row in rows]
