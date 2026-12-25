"""Tests de l'outil de rapports."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import update

import app.tools  # noqa: F401
from app.db.models import Approval, AuditLog, Report, Request
from app.tools.base import ToolArgsError, args_hash, execute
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


# --- rapport « ventes » : ce qu'il mesure vraiment --------------------------------------------

def _ventes(db, **periode):
    return execute("reports.generate", {"report_type": "ventes", **(periode or _periode())}, db)["content_md"]


def _modifier(db, record_id, status, jour=None):
    """Modifie un contact par l'outil, avec une approbation ; `jour` antidate l'événement du journal."""
    args = {"record_type": "contact", "record_id": record_id, "fields": {"status": status}}
    demande = Request(id=str(uuid4()), channel="chat", user_id="sara", raw_message="x", status="running")
    db.add(demande)
    db.flush()
    db.add(Approval(request_id=demande.id, step_id=1, tool="crm.update", args=args,
                    args_hash=args_hash(args), status="approved"))
    db.flush()
    execute("crm.update", args, db, request_id=demande.id, step_id=1)
    if jour:
        db.execute(update(AuditLog).where(AuditLog.request_id == demande.id)
                   .values(ts=datetime.combine(jour, time(12))))


def test_ventes_un_contact_cree_n_est_pas_un_contact_modifie(db):
    """Les cinq contacts de démonstration viennent d'être créés, aucun n'a été modifié."""
    assert "| Contacts modifiés | 0 |" in _ventes(db)


def test_ventes_compte_les_contacts_modifies_une_fois_chacun(db):
    _modifier(db, 3, "inactif")
    _modifier(db, 3, "prospect")
    _modifier(db, 4, "inactif")
    assert "| Contacts modifiés | 2 |" in _ventes(db)


def test_ventes_une_modification_sans_effet_ne_compte_pas(db):
    _modifier(db, 3, "actif")
    assert "| Contacts modifiés | 0 |" in _ventes(db)


def test_ventes_une_modification_ulterieure_n_efface_pas_celle_de_la_periode(db):
    _modifier(db, 3, "inactif", jour=date(2026, 11, 10))
    _modifier(db, 3, "actif", jour=date(2026, 12, 10))
    novembre = {"period_start": "2026-11-01", "period_end": "2026-11-30"}
    octobre = {"period_start": "2026-10-01", "period_end": "2026-10-31"}
    assert "| Contacts modifiés | 1 |" in _ventes(db, **novembre)
    assert "| Contacts modifiés | 0 |" in _ventes(db, **octobre)


def test_ventes_dit_qu_il_ne_contient_aucun_chiffre_de_vente(db):
    content = _ventes(db)
    assert "aucune vente" in content and "| Contacts actifs (à ce jour) | 5 |" in content
    autre = execute("reports.generate", {"report_type": "taches", **_periode()}, db)["content_md"]
    assert "aucune vente" not in autre
