"""Règles du code sur la forme d'un plan : outils permis par intention, longueur, répétitions.

La table est tirée du document d'architecture (intentions de la section 5, catalogue de la
section 9.2). Une étape dont l'outil n'est pas permis pour l'intention est retirée du plan ;
la demande n'est refusée que si le plan restant est vide, si une étape restante dépendait de
l'étape retirée, ou si le plan restant dépasse un plafond.

Une étape strictement répétée (même outil, mêmes arguments) fait d'abord refuser le plan : le
modèle est invité à le corriger. Si la répétition persiste à la replanification, elle est retirée.
"""
from __future__ import annotations

import json
from collections import Counter
from typing import NamedTuple

import app.tools  # noqa: F401 - enregistre les outils
from app.schemas import IntentType, Plan, Step
from app.tools.base import REGISTRY

LOOKUP_TOOLS = frozenset({"crm.search", "crm.get"})
MODIFYING_TOOLS = frozenset({"crm.update", "crm.delete", "tasks.update", "tasks.delete"})
ALLOWED_TOOLS: dict[IntentType, frozenset[str]] = {
    IntentType.CREATE_TASK: frozenset({"tasks.create"}),
    IntentType.UPDATE_RECORD: LOOKUP_TOOLS | MODIFYING_TOOLS | {"tasks.list"},
    IntentType.PREPARE_EMAIL: LOOKUP_TOOLS | {"email.draft"},
    IntentType.SEND_EMAIL: LOOKUP_TOOLS | {"email.draft", "email.send"},
    IntentType.GENERATE_REPORT: frozenset({"reports.generate"}),
    IntentType.SEARCH: LOOKUP_TOOLS | {"tasks.list"},
    IntentType.OTHER: frozenset(),
}
# Plus long plan légitime de chaque intention (voir DECISIONS.md, décision 67).
MAX_STEPS: dict[IntentType, int] = {
    IntentType.CREATE_TASK: 1, IntentType.UPDATE_RECORD: 6, IntentType.PREPARE_EMAIL: 2,
    IntentType.SEND_EMAIL: 3, IntentType.GENERATE_REPORT: 1, IntentType.SEARCH: 2,
    IntentType.OTHER: 0,
}
MAX_CALLS_PER_TOOL = 1
MAX_CALLS_MODIFYING_TOOL = 6
REPEATED = "étape répétée : même outil et mêmes arguments qu'une étape précédente"


class PolicyResult(NamedTuple):
    """Plan après application des règles, étapes retirées, et anomalie éventuelle."""

    plan: Plan
    dropped: tuple[Step, ...]
    error: str | None


def max_calls(tool: str) -> int:
    """Nombre maximal d'appels au même outil dans un plan."""
    return MAX_CALLS_MODIFYING_TOOL if tool in MODIFYING_TOOLS else MAX_CALLS_PER_TOOL


def _step_key(tool: str, args: dict) -> str:
    """Empreinte d'une étape : outil et arguments, sans tenir compte de l'ordre des clés."""
    return f"{tool} {json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)}"


def _not_permitted(step: Step, intent: IntentType) -> bool:
    """Vrai pour un outil du registre qui n'est pas permis pour cette intention.

    Un outil absent du registre n'est pas retiré : il fait refuser le plan (section 15).
    """
    return step.tool in REGISTRY and step.tool not in ALLOWED_TOOLS[intent]


def _drop_error(kept: list[Step], dropped: list[Step], intent: IntentType) -> str | None:
    """Anomalie si le retrait des étapes non permises rend le plan inutilisable."""
    if not dropped:
        return None
    tools = ", ".join(sorted({step.tool for step in dropped}))
    if not kept:
        allowed = ", ".join(sorted(ALLOWED_TOOLS[intent])) or "aucun"
        return (f"aucune étape du plan n'est permise pour une demande « {intent.value} » "
                f"(outils proposés : {tools} ; outils permis : {allowed})")
    dropped_ids = {step.id for step in dropped}
    for step in kept:
        blocked = dropped_ids & set(step.depends_on)
        if blocked:
            return (f"étape {step.id} ({step.tool}) : dépend de l'étape {min(blocked)}, retirée "
                    f"parce que son outil n'est pas permis pour une demande « {intent.value} »")
    return None


def limits_error(plan: Plan, intent: IntentType) -> str | None:
    """Anomalie de longueur ou de répétition : trop d'étapes, outil trop appelé, doublon."""
    if len(plan.steps) > MAX_STEPS[intent]:
        return (f"le plan compte {len(plan.steps)} étapes, le maximum pour une demande "
                f"« {intent.value} » est {MAX_STEPS[intent]}")
    for tool, count in Counter(step.tool for step in plan.steps).items():
        if count > max_calls(tool):
            return (f"l'outil « {tool} » est appelé {count} fois, le maximum est {max_calls(tool)}")
    seen: set[str] = set()
    for step in plan.steps:
        key = _step_key(step.tool, step.args)
        if key in seen:
            return f"étape {step.id} : étape en double (même outil « {step.tool} », mêmes arguments)"
        seen.add(key)
    return None


def drop_repeats(plan: Plan) -> tuple[Plan, tuple[Step, ...]]:
    """Retire les étapes strictement répétées ; la première occurrence reste."""
    seen: set[str] = set()
    kept: list[Step] = []
    repeated: list[Step] = []
    for step in plan.steps:
        key = _step_key(step.tool, step.args)
        (repeated if key in seen else kept).append(step)
        seen.add(key)
    if not repeated:
        return plan, ()
    return plan.model_copy(update={"steps": kept}), tuple(repeated)


def drop_reason(step: Step, intent: IntentType) -> str:
    """Raison du retrait d'une étape, telle qu'elle est écrite au journal."""
    if _not_permitted(step, intent):
        return f"outil non permis pour une demande « {intent.value} »"
    return REPEATED


def enforce_policy(plan: Plan, intent: IntentType, *, drop_repeated: bool = False) -> PolicyResult:
    """Retire les étapes non permises, puis vérifie que le plan restant tient debout.

    Avec `drop_repeated` (replanification), les étapes strictement répétées sont retirées aussi.
    """
    dropped = [step for step in plan.steps if _not_permitted(step, intent)]
    kept = [step for step in plan.steps if not _not_permitted(step, intent)]
    remaining = plan.model_copy(update={"steps": kept})
    error = _drop_error(kept, dropped, intent)
    if not drop_repeated:
        return PolicyResult(remaining, tuple(dropped), error)
    remaining, repeated = drop_repeats(remaining)
    return PolicyResult(remaining, tuple(dropped) + repeated, error)
