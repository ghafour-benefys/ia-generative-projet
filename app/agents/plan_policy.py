"""Règles du code sur la forme d'un plan : outils permis par intention, longueur, doublons.

La table est tirée du document d'architecture (intentions de la section 5, catalogue de la
section 9.2). Un outil hors de la table de son intention fait refuser le plan.
"""
from __future__ import annotations

import json

from app.schemas import IntentType, Plan

LOOKUP_TOOLS = frozenset({"crm.search", "crm.get"})
ALLOWED_TOOLS: dict[IntentType, frozenset[str]] = {
    IntentType.CREATE_TASK: frozenset({"tasks.create"}),
    IntentType.UPDATE_RECORD: LOOKUP_TOOLS | {"crm.update", "crm.delete", "tasks.list",
                                              "tasks.update", "tasks.delete"},
    IntentType.PREPARE_EMAIL: LOOKUP_TOOLS | {"email.draft"},
    IntentType.SEND_EMAIL: LOOKUP_TOOLS | {"email.draft", "email.send"},
    IntentType.GENERATE_REPORT: frozenset({"reports.generate"}),
    IntentType.SEARCH: LOOKUP_TOOLS | {"tasks.list"},
    IntentType.OTHER: frozenset(),
}
MAX_PLAN_STEPS = 6


def _step_key(tool: str, args: dict) -> str:
    """Empreinte d'une étape : outil et arguments, sans tenir compte de l'ordre des clés."""
    return f"{tool} {json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)}"


def plan_policy_error(plan: Plan, intent: IntentType) -> str | None:
    """Renvoie la première anomalie de forme du plan, ou `None` s'il respecte les règles."""
    if len(plan.steps) > MAX_PLAN_STEPS:
        return f"le plan compte {len(plan.steps)} étapes, le maximum est {MAX_PLAN_STEPS}"
    seen: set[str] = set()
    for step in plan.steps:
        if step.tool not in ALLOWED_TOOLS[intent]:
            return (f"étape {step.id} : l'outil « {step.tool} » n'est pas permis pour une demande "
                    f"« {intent.value} » (outils permis : {', '.join(sorted(ALLOWED_TOOLS[intent]))})")
        key = _step_key(step.tool, step.args)
        if key in seen:
            return f"étape {step.id} : étape en double (même outil « {step.tool} », mêmes arguments)"
        seen.add(key)
    return None
