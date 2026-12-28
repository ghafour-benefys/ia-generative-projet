"""Indicateurs calculés à partir du journal d'audit (section 17), en lecture seule."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AuditLog

LLM_EVENTS = ("llm_call", "llm_retry")
TOOL_EVENTS = ("tool_called", "tool_failed")
QUANTILES = {"min_ms": 0.0, "q1_ms": 0.25, "median_ms": 0.5, "q3_ms": 0.75, "max_ms": 1.0}
DECISIONS = ("approved", "edited", "rejected", "expired")


def _rate(part: int, total: int) -> float | None:
    """Part du total ; `None` sans aucune mesure, pour ne pas afficher un faux « 0 % »."""
    return part / total if total else None


def _llm(db: Session, events: dict[str, int]) -> dict:
    """Appels au modèle : durée moyenne et part des sorties refusées puis relancées."""
    calls = sum(events.get(name, 0) for name in LLM_EVENTS)
    average = db.scalar(select(func.avg(AuditLog.duration_ms)).where(AuditLog.event.in_(LLM_EVENTS)))
    retries = events.get("llm_retry", 0)
    return {"calls": calls, "average_ms": round(average) if average is not None else None,
            "retries": retries, "retry_rate": _rate(retries, calls)}


def _clarification(db: Session, requests: int) -> dict:
    """Demandes ayant reçu au moins une question."""
    asked = db.scalar(select(func.count(AuditLog.request_id.distinct())).where(
        AuditLog.actor == "clarifier", AuditLog.event == "answer_sent")) or 0
    return {"requests": asked, "rate": _rate(asked, requests)}


def _approvals(db: Session) -> dict:
    """Décisions sur les actions sensibles ; une expiration compte comme un refus (section 10.1)."""
    payloads = db.scalars(select(AuditLog.payload).where(AuditLog.event == "approval_decided"))
    counts = Counter((payload or {}).get("decision") for payload in payloads)
    total = sum(counts[name] for name in DECISIONS)
    return {"decisions": total, **{name: counts[name] for name in DECISIONS},
            "approval_rate": _rate(counts["approved"] + counts["edited"], total),
            "refusal_rate": _rate(counts["rejected"] + counts["expired"], total)}


def _tools(events: dict[str, int]) -> dict:
    """Appels d'outils et part des échecs."""
    failures = events.get("tool_failed", 0)
    calls = events.get("tool_called", 0) + failures
    return {"calls": calls, "failures": failures, "failure_rate": _rate(failures, calls)}


def _quantile(ordered: list[int], part: float) -> int:
    """Quantile d'une liste triée, par interpolation linéaire."""
    position = part * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (position - low))


def _by_agent(db: Session) -> list[dict]:
    """Répartition des durées d'appel au modèle, agent par agent."""
    durations: dict[str, list[int]] = {}
    for actor, ms in db.execute(select(AuditLog.actor, AuditLog.duration_ms).where(
            AuditLog.event.in_(LLM_EVENTS), AuditLog.duration_ms.is_not(None))
            .order_by(AuditLog.actor, AuditLog.duration_ms)):
        durations.setdefault(actor, []).append(ms)
    return [{"agent": actor, "calls": len(ms),
             **{name: _quantile(ms, part) for name, part in QUANTILES.items()}}
            for actor, ms in durations.items()]


def _by_tool(db: Session) -> list[dict]:
    """Appels et échecs de chaque outil."""
    calls: Counter = Counter()
    failures: Counter = Counter()
    for actor, event, count in db.execute(
            select(AuditLog.actor, AuditLog.event, func.count()).where(AuditLog.event.in_(TOOL_EVENTS))
            .group_by(AuditLog.actor, AuditLog.event)):
        tool = actor.removeprefix("tool:")
        calls[tool] += count
        failures[tool] += count if event == "tool_failed" else 0
    return [{"tool": tool, "calls": calls[tool], "failures": failures[tool]} for tool in sorted(calls)]


def _by_day(db: Session) -> list[dict]:
    """Nombre de demandes par jour (UTC), au jour de leur premier événement."""
    starts = db.scalars(select(func.min(AuditLog.ts)).where(AuditLog.request_id.is_not(None))
                        .group_by(AuditLog.request_id))
    days = Counter(start.date().isoformat() for start in starts)
    return [{"day": day, "requests": days[day]} for day in sorted(days)]


def compute_indicators(db: Session) -> dict:
    """Indicateurs sur tout le journal ; un taux est une fraction entre 0 et 1, ou `None`."""
    events = {name: count for name, count in db.execute(
        select(AuditLog.event, func.count()).group_by(AuditLog.event))}
    requests = db.scalar(select(func.count(AuditLog.request_id.distinct()))) or 0
    return {"requests": requests, "llm": _llm(db, events),
            "clarification": _clarification(db, requests),
            "approvals": _approvals(db), "tools": _tools(events),
            "details": {"agents": _by_agent(db), "tools": _by_tool(db), "days": _by_day(db)}}
