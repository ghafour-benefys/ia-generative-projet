"""État partagé du graphe."""
from __future__ import annotations

from typing import TypedDict

from app.schemas import Intent, Plan


class AgentState(TypedDict):
    """État d'une demande, sauvegardé à chaque nœud par le checkpointer."""

    request_id: str
    channel: str
    user_id: str
    raw_message: str
    history: list[dict]
    intent: Intent | None
    plan: Plan | None
    current_step: int | None
    pending_approvals: list[int]
    results: list[dict]
    error: str | None
    final_answer: str | None
