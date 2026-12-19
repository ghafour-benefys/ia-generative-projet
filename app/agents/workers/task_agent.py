"""Agent tâches : créer, lister, modifier, supprimer des tâches."""
from __future__ import annotations

from app.agents.workers import run_step
from app.state import AgentState

ALLOWED_TOOLS = ("tasks.",)


def task_agent_node(state: AgentState) -> dict:
    """Exécute l'étape courante avec les seuls outils `tasks.*`."""
    return run_step(state, ALLOWED_TOOLS)
