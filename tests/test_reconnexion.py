"""Coupure de la base : reconnexion du checkpointer, état annoncé, aucune double exécution."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import graph
from app.db.models import AuditLog
from app.db.session import session_scope
from tests.graph_helpers import approvals, decide_step, request_row, submit

MAJ = "Passe le statut du contact 3 à inactif"


class FauxPool:
    """Remplace `ConnectionPool` : garde ses réglages, ne se connecte à rien."""

    check_connection = object()

    def __init__(self, conninfo, **options):
        self.conninfo, self.options, self.ferme = conninfo, options, False

    def close(self):
        self.ferme = True


@pytest.fixture
def postgres(monkeypatch):
    """Configure PostgreSQL sans serveur : pool et checkpointer simulés."""
    import psycopg_pool
    from langgraph.checkpoint.postgres import PostgresSaver

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://agent:x@db:5432/agent")
    monkeypatch.setattr(psycopg_pool, "ConnectionPool", FauxPool)
    monkeypatch.setattr(PostgresSaver, "setup", lambda self: None)


def test_connexion_verifiee_avant_chaque_usage(postgres):
    """Une connexion coupée (veille, redémarrage de la base) est remplacée, pas réutilisée."""
    saver, pool = graph.make_checkpointer()
    assert saver.conn is pool and pool.conninfo == "postgresql://agent:x@db:5432/agent"
    assert pool.options["check"] is FauxPool.check_connection
    assert pool.options["kwargs"]["autocommit"] is True and pool.options["open"] is True
    assert pool.options["timeout"] <= 10


def test_health_signale_l_etat_des_demandes_injoignable(monkeypatch):
    from app.main import app

    with TestClient(app) as client:
        assert client.get("/health").json()["db"] == "ok"

        def coupe(*args):
            raise OSError("the connection is closed")

        monkeypatch.setattr(type(graph.get_graph().checkpointer), "get_tuple", coupe)
        assert client.get("/health").json()["db"] == "error"


def test_un_seul_graphe_meme_si_deux_demandes_arrivent_ensemble(monkeypatch):
    from threading import Barrier, Thread

    crees, depart, original = [], Barrier(4), graph.make_checkpointer
    monkeypatch.setattr(graph, "make_checkpointer", lambda: crees.append(1) or original())

    def demande():
        depart.wait()
        graph.get_graph()

    fils = [Thread(target=demande) for _ in range(4)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()
    assert len(crees) == 1


@pytest.mark.parametrize("panne", range(1, 9))
def test_coupure_pendant_la_reprise_jamais_deux_executions(monkeypatch, panne):
    """La sauvegarde de l'état échoue au n-ième accès après l'accord : l'outil s'exécute une fois au plus."""
    request_id = submit(MAJ)
    saver, appels = type(graph.get_graph().checkpointer), []
    with monkeypatch.context() as patch:
        for nom in ("get_tuple", "put", "put_writes"):
            original = getattr(saver, nom)

            def acces(self, *args, _original=original, **kwargs):
                appels.append(1)
                if len(appels) == panne:
                    raise OSError("the connection is closed")
                return _original(self, *args, **kwargs)

            patch.setattr(saver, nom, acces)
        decide_step(request_id, 1, "approve")
    assert len(appels) >= panne  # la coupure a bien eu lieu
    with session_scope() as db:
        executions = db.scalars(select(AuditLog).where(AuditLog.request_id == request_id,
                                                       AuditLog.actor == "tool:crm.update")).all()
    assert len(executions) <= 1
    assert approvals(request_id)[0].status == "approved"
    assert request_row(request_id).status in ("done", "failed")
