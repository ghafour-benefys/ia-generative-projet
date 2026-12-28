"""Outil de génération de rapports en Markdown."""
from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

from jinja2 import Template
from pydantic import BaseModel, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import AuditLog, EmailDraft, Report
from app.schemas import Risk
from app.tools.base import Tool, register
from app.tools.crm import count_active
from app.tools.tasks import read_tasks

REPORT_TYPES = ("ventes", "taches", "activite")

NOTES = {"ventes": "Ce rapport mesure l'activité commerciale : contacts et emails. L'application "
                   "n'enregistre aucune vente (ni commande, ni montant)."}

TEMPLATE = Template(
    "# Rapport {{ report_type }}\n\n"
    "Période : du {{ start }} au {{ end }}\n\n"
    "{% if note %}{{ note }}\n\n{% endif %}"
    "{% if commentary %}{{ commentary }}\n\n{% endif %}"
    "| Indicateur | Valeur |\n|---|---|\n"
    "{% for label, value in rows %}| {{ label }} | {{ value }} |\n{% endfor %}"
)


class ReportArgs(BaseModel):
    """Arguments de `reports.generate`."""

    report_type: str
    period_start: date
    period_end: date
    commentary: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "ReportArgs":
        """Contrôle le type de rapport et l'ordre des dates."""
        if self.report_type not in REPORT_TYPES:
            raise ValueError(f"report_type doit valoir l'un de {REPORT_TYPES}")
        if self.period_end < self.period_start:
            raise ValueError("period_end précède period_start")
        return self


def _bounds(args: ReportArgs) -> tuple[datetime, datetime]:
    """Bornes horaires de la période."""
    return datetime.combine(args.period_start, time.min), datetime.combine(args.period_end, time.max)


def _count(db: Session, column, *conditions) -> int:
    """Compte les lignes vérifiant les conditions."""
    return db.scalar(select(func.count(column)).where(*conditions)) or 0


def _modified_contacts(db: Session, start: datetime, end: datetime) -> int:
    """Contacts réellement modifiés pendant la période, d'après le journal d'audit.

    `Contact.updated_at` ne convient pas : il est rempli dès la création et ne garde que la dernière date.
    """
    payloads = db.scalars(select(AuditLog.payload).where(
        AuditLog.event == "tool_called", AuditLog.actor == "tool:crm.update",
        AuditLog.ts.between(start, end)))
    results = [payload["result"] for payload in payloads]
    return len({r["record_id"] for r in results if r["before"] != r["after"]})


def _created_tasks(db: Session, start: datetime, end: datetime) -> list[str]:
    """Statuts des tâches créées pendant la période, dans la source active."""
    return [task.status for task in read_tasks(db) if start <= task.created_at <= end]


def _rows(args: ReportArgs, db: Session) -> list[tuple[str, int]]:
    """Agrège les indicateurs du rapport demandé."""
    start, end = _bounds(args)
    if args.report_type == "taches":
        created = _created_tasks(db, start, end)
        return [("Tâches créées", len(created)), ("Tâches à faire", created.count("a_faire")),
                ("Tâches terminées", created.count("termine"))]
    if args.report_type == "ventes":
        return [("Contacts actifs (à ce jour)", count_active(db)),
                ("Contacts modifiés", _modified_contacts(db, start, end)),
                ("Emails envoyés", _count(db, EmailDraft.id, EmailDraft.sent_at.between(start, end)))]
    return [("Tâches créées", len(_created_tasks(db, start, end))),
            ("Emails envoyés", _count(db, EmailDraft.id, EmailDraft.sent_at.between(start, end))),
            ("Appels d'outils", _count(db, AuditLog.id, AuditLog.event == "tool_called",
                                       AuditLog.ts.between(start, end)))]


def generate_report(args: ReportArgs, db: Session) -> dict:
    """Produit le rapport, l'enregistre en base et dans un fichier Markdown."""
    content = TEMPLATE.render(report_type=args.report_type, start=args.period_start.isoformat(),
                              end=args.period_end.isoformat(), rows=_rows(args, db),
                              commentary=args.commentary, note=NOTES.get(args.report_type))
    report = Report(report_type=args.report_type, period_start=args.period_start,
                    period_end=args.period_end, content_md=content,
                    request_id=db.info.get("request_id"))
    db.add(report)
    db.flush()
    folder = Path(get_settings().reports_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"rapport_{report.id}_{args.report_type}.md"
    path.write_text(content, encoding="utf-8")
    report.file_path = str(path)
    db.flush()
    return {"report_id": report.id, "file_path": report.file_path, "content_md": content}


register(Tool(name="reports.generate",
              description="Produit un rapport (report_type : ventes|taches|activite, period_start, period_end).",
              args_schema=ReportArgs, risk=Risk.LOW, handler=generate_report))
