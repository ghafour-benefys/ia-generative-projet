"""Tests de l'outil de rapports."""
from datetime import date, timedelta
from pathlib import Path

import pytest

import app.tools  # noqa: F401
from app.db.models import Report
from app.tools.base import ToolArgsError, execute
from tests.tools.helpers import audit_events


def _periode():
    today = date.today()
    return {"period_start": (today - timedelta(days=7)).isoformat(),
            "period_end": (today + timedelta(days=1)).isoformat()}


@pytest.mark.parametrize("report_type", ["ventes", "taches", "activite"])
def test_reports_generate(db, report_type):
    execute("tasks.create", {"title": "A"}, db)
    result = execute("reports.generate", {"report_type": report_type, **_periode()}, db,
                     request_id="r1", step_id=1)
    report = db.get(Report, result["report_id"])
    assert report.report_type == report_type and report.request_id == "r1"
    assert f"# Rapport {report_type}" in report.content_md
    assert Path(report.file_path).read_text(encoding="utf-8") == report.content_md
    assert ("tool:reports.generate", "tool_called") in audit_events(db)


def test_rapport_taches_compte_les_taches(db):
    execute("tasks.create", {"title": "A"}, db)
    execute("tasks.create", {"title": "B"}, db)
    result = execute("reports.generate", {"report_type": "taches", **_periode()}, db)
    assert "| Tâches créées | 2 |" in result["content_md"]


def test_rapport_type_ou_periode_invalide(db):
    with pytest.raises(ToolArgsError):
        execute("reports.generate", {"report_type": "meteo", **_periode()}, db)
    with pytest.raises(ToolArgsError):
        execute("reports.generate", {"report_type": "ventes", "period_start": "2026-02-01",
                                     "period_end": "2026-01-01"}, db)
