"""Création de l'application FastAPI."""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.agents.approval import expire_stale_approvals
from app.api import approvals, audit, integrations, requests
from app.channels import email_inbox, webhook
from app.config import SIMULATED
from app.connectors.registry import connector_status
from app.db.session import init_db, session_scope
from app.graph import check_checkpointer, close_graphs, resume_request
from app.llm import get_llm, is_loading
from app.tools.base import REGISTRY, effective_risk
from app.warmup import start_warmup


def _resume_expired() -> None:
    """Au démarrage, traite comme des refus les approbations expirées."""
    with session_scope() as db:
        expired = expire_stale_approvals(db)
    for request_id in expired:
        resume_request(request_id, "expired")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Prépare la base, le modèle et la relève IMAP au démarrage ; libère les ressources à l'arrêt."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    init_db()
    _resume_expired()
    start_warmup()
    stop_polling = email_inbox.start_polling()
    yield
    if stop_polling is not None:
        stop_polling.set()
    close_graphs()


app = FastAPI(title="Agent d'automatisation des tâches métier", version="1.0.0", lifespan=lifespan)
app.include_router(requests.router)
app.include_router(approvals.router)
app.include_router(audit.router)
app.include_router(integrations.router)
app.include_router(webhook.router)


@app.get("/tools", tags=["tools"])
def list_tools() -> list[dict]:
    """Catalogue des outils et leur niveau de risque."""
    return [{"name": tool.name, "description": tool.description,
             "risk": effective_risk(tool.name, {}).value,
             "args_schema": tool.args_schema.model_json_schema()} for tool in REGISTRY.values()]


def _db_status() -> str:
    """État de la base : tables de l'application et état sauvegardé des demandes."""
    try:
        with session_scope() as db:
            db.execute(text("SELECT 1"))
        check_checkpointer()
    except Exception:  # noqa: BLE001 - toute panne signifie « base indisponible »
        return "error"
    return "ok"


def _llm_status() -> str:
    """État du modèle (Ollama ou LLM simulé) ; `loading` pendant son chargement."""
    if is_loading():
        return "loading"
    try:
        return "ok" if get_llm().is_available() else "unavailable"
    except Exception:  # noqa: BLE001 - configuration invalide comprise
        return "unavailable"


@app.get("/health", tags=["health"])
def health() -> dict:
    """État de l'API, de la base et du LLM, et des connecteurs dès qu'un service réel est choisi."""
    status = {"api": "ok", "db": _db_status(), "llm": _llm_status()}
    connectors = connector_status()
    if any(item["mode"] != SIMULATED for item in connectors.values()):
        status["connectors"] = connectors
    return status
