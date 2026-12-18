"""Moteur SQLAlchemy, sessions et création des tables."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Base, Contact

_engines: dict[str, Engine] = {}

DEMO_CONTACTS = [
    ("Sara Benali", "sara.benali@exemple.com", "Interne"),
    ("Karim Haddad", "karim.haddad@exemple.com", "Interne"),
    ("Claire Dupont", "claire.dupont@atlas-industries.fr", "Atlas"),
    ("Marc Lefèvre", "marc.lefevre@nova-conseil.fr", "Nova"),
    ("Julie Moreau", "julie.moreau@orion-tech.fr", "Orion"),
]


def get_engine() -> Engine:
    """Renvoie le moteur de la base configurée, créé une fois par URL."""
    url = get_settings().database_url
    if url not in _engines:
        _engines[url] = _create_engine(url)
    return _engines[url]


def _create_engine(url: str) -> Engine:
    """Crée le moteur et, pour SQLite, le dossier du fichier."""
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def init_db() -> None:
    """Crée les tables manquantes et les contacts de démonstration."""
    Base.metadata.create_all(get_engine())
    with session_scope() as db:
        if db.scalar(select(Contact.id).limit(1)) is None:
            db.add_all(Contact(name=n, email=e, company=c) for n, e, c in DEMO_CONTACTS)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Ouvre une session, valide à la sortie, annule en cas d'erreur."""
    session = Session(get_engine(), expire_on_commit=False)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
