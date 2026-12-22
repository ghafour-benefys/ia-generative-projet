"""Données de démonstration : réalistes, rejouables, sans gêner les scénarios."""
import importlib.util
from pathlib import Path

from sqlalchemy import func, select

from app.agents.validation import matching_contacts
from app.db.models import Contact, EmailDraft, Task
from app.db.session import session_scope

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "seed_demo.py"


def _seed():
    spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.seed()


def _counts():
    with session_scope() as db:
        return tuple(db.scalar(select(func.count(model.id))) for model in (Contact, Task, EmailDraft))


def test_seed_ajoute_contacts_taches_et_emails():
    added = _seed()
    contacts, tasks, drafts = _counts()
    assert added == {"contacts": contacts - 5, "taches": tasks, "emails": drafts}
    assert contacts >= 8 and tasks >= 8 and drafts >= 4
    with session_scope() as db:
        assert {task.status for task in db.scalars(select(Task))} == {"a_faire", "termine"}
        assert db.scalars(select(EmailDraft.status)).all().count("envoye") >= 3


def test_seed_rejouable_sans_doublon():
    _seed()
    before = _counts()
    assert _seed() == {"contacts": 0, "taches": 0, "emails": 0}
    assert _counts() == before


def test_seed_ne_derange_pas_les_scenarios_de_demonstration():
    """Le contact 3 reste Claire Dupont et chaque client de démonstration reste unique."""
    _seed()
    with session_scope() as db:
        assert db.get(Contact, 3).name == "Claire Dupont" and db.get(Contact, 3).status == "actif"
        for company in ("Atlas", "Nova", "Orion"):
            assert len(matching_contacts(company, db)) == 1
        emails = db.scalars(select(Contact.email)).all()
        assert len(emails) == len(set(emails))
