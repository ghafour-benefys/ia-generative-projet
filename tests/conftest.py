"""Configuration commune des tests : LLM simulé et base SQLite temporaire."""
from __future__ import annotations

import smtplib

import httpx
import pytest

from app import llm
from app.connectors import http


def _no_network(*args, **kwargs):
    """Remplace tout accès à un vrai service : un test qui en tente un échoue."""
    raise AssertionError("un test a tenté de joindre un vrai service")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    """Isole chaque test : backend simulé, base et rapports temporaires."""
    monkeypatch.setenv("LLM_BACKEND", "fake")
    monkeypatch.setattr(http, "TRANSPORT", httpx.MockTransport(_no_network))
    monkeypatch.setattr(smtplib, "SMTP", _no_network)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _no_network)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("INTERNAL_EMAIL_DOMAIN", "exemple.com")
    monkeypatch.setenv("WEBHOOK_TOKEN", "jeton-test")
    monkeypatch.setenv("USER_TOKENS", "chef:validateur:jeton-validateur-test,"
                                      "sara:utilisateur:jeton-utilisateur-test")
    monkeypatch.setenv("VALIDATOR_TOKEN", "jeton-validateur-test")
    for name in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "EMAIL_CONNECTOR", "TASKS_CONNECTOR",
                 "CRM_CONNECTOR", "NOTIFY_CONNECTOR"):
        monkeypatch.delenv(name, raising=False)
    yield
    llm.set_llm(None)


@pytest.fixture
def db():
    """Session sur une base vierge avec les tables et les contacts de démonstration."""
    from app.db.session import init_db, session_scope

    init_db()
    with session_scope() as session:
        yield session


@pytest.fixture(autouse=True)
def _close_graphs():
    """Ferme les checkpointers ouverts pendant le test."""
    yield
    from app.api.approvals import _remote_cache
    from app.graph import close_graphs

    _remote_cache.clear()

    close_graphs()


@pytest.fixture
def plan_tous_outils(monkeypatch):
    """Lève la table des outils permis et le plafond par intention, pour les tests d'exécution du graphe
    qui scriptent un plan mêlant plusieurs domaines (la table a ses propres tests)."""
    import app.tools  # noqa: F401
    from app.agents import plan_policy
    from app.tools.base import REGISTRY

    monkeypatch.setattr(plan_policy, "ALLOWED_TOOLS",
                        {intent: frozenset(REGISTRY) for intent in plan_policy.ALLOWED_TOOLS})
    monkeypatch.setattr(plan_policy, "MAX_STEPS", {intent: 6 for intent in plan_policy.MAX_STEPS})
