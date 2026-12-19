"""Agent CRM : rechercher, lire, modifier, supprimer des enregistrements."""
from __future__ import annotations

from app.agents.workers import run_step
from app.state import AgentState

ALLOWED_TOOLS = ("crm.",)


def crm_agent_node(state: AgentState) -> dict:
    """Exécute l'étape courante avec les seuls outils `crm.*`."""
    return run_step(state, ALLOWED_TOOLS)
