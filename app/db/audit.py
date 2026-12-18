"""Journal d'audit : fonction `log_event`."""
from __future__ import annotations

import json
import logging
from typing import Callable

from sqlalchemy.orm import Session

from app.db.models import AuditLog

EVENTS = frozenset({
    "llm_call", "llm_retry", "plan_created", "approval_requested",
    "approval_decided", "tool_called", "tool_failed", "answer_sent",
})

_logger = logging.getLogger("agent.audit")


def log_event(db: Session, request_id: str | None, actor: str, event: str,
              payload: dict | None = None, duration_ms: int | None = None) -> AuditLog:
    """Ajoute une ligne à `audit_log` et l'émet en JSON structuré."""
    if event not in EVENTS:
        raise ValueError(f"Événement d'audit inconnu : {event}")
    safe_payload = json.loads(json.dumps(payload, default=str)) if payload is not None else None
    row = AuditLog(request_id=request_id, actor=actor, event=event,
                   payload=safe_payload, duration_ms=duration_ms)
    db.add(row)
    db.flush()
    _logger.info(json.dumps({"request_id": request_id, "actor": actor, "event": event,
                             "duration_ms": duration_ms}, ensure_ascii=False))
    return row


def llm_logger(request_id: str | None, actor: str) -> Callable[[str, dict, int], None]:
    """Renvoie un enregistreur d'événements LLM écrivant dans `audit_log`."""
    from app.db.session import session_scope

    def _write(event: str, payload: dict, duration_ms: int) -> None:
        with session_scope() as db:
            log_event(db, request_id, actor, event, payload, duration_ms)

    return _write
