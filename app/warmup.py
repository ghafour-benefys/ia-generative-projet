"""Échauffement du modèle : chargement, puis première lecture du prompt de chaque agent.

Lancé en arrière-plan au démarrage de l'API, et à la main par `scripts/warm_up.py`.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import httpx

import app.tools  # noqa: F401 - enregistre les outils décrits dans les prompts
from app import llm
from app.agents.planner import catalogue
from app.agents.workers import describe_tools, email_agent, report_agent
from app.config import get_settings
from app.prompts import load_prompt

_logger = logging.getLogger("agent.warmup")
SCHEMA = {"title": "Echauffement", "type": "object",
          "properties": {"ok": {"type": "string"}}, "required": ["ok"]}
# Ollama peut démarrer après l'API : quelques essais espacés avant d'abandonner.
MAX_ATTEMPTS = 5
RETRY_DELAY_S = 5.0


def agent_prompts() -> dict[str, str]:
    """Prompt système de chaque agent, rendu comme le fait l'application."""
    return {
        "router": load_prompt("router"),
        "clarifier": load_prompt("clarifier"),
        "planner": load_prompt("planner", catalogue=catalogue()),
        "email_agent": load_prompt("email_agent", outils=describe_tools(email_agent.ALLOWED_TOOLS)),
        "report_agent": load_prompt("report_agent",
                                    outils=describe_tools(report_agent.ALLOWED_TOOLS)),
        "summarizer": load_prompt("summarizer"),
    }


def warm_up(report: Callable[[str], None]) -> None:
    """Charge `LLM_MODEL` et lui fait lire chaque prompt, avec le délai long ; `report` reçoit les durées."""
    settings = get_settings()
    client = llm.OllamaClient(timeout_s=settings.llm_load_timeout_s)
    started = time.perf_counter()
    client.ensure_loaded()
    report(f"Modèle « {settings.llm_model} » chargé en {time.perf_counter() - started:.1f} s.")
    for name, system in agent_prompts().items():
        prompt_started = time.perf_counter()
        client.chat([{"role": "system", "content": system},
                     {"role": "user", "content": "<demande>ok</demande>"}], SCHEMA)
        report(f"  prompt « {name} » lu en {time.perf_counter() - prompt_started:.1f} s")
    report(f"Modèle « {settings.llm_model} » prêt en {time.perf_counter() - started:.1f} s.")


def start_warmup() -> threading.Thread | None:
    """Lance l'échauffement en arrière-plan ; les demandes attendent sa fin. Rien avec le LLM simulé."""
    if get_settings().llm_backend != "ollama":
        return None
    llm.begin_warmup()
    thread = threading.Thread(target=_run, name="warmup", daemon=True)
    thread.start()
    return thread


def _run() -> None:
    """Échauffe le modèle ; quoi qu'il arrive, libère les demandes en attente."""
    try:
        _try_warm_up()
    except Exception:  # noqa: BLE001 - l'API doit rester debout
        _logger.exception("Échauffement abandonné : erreur imprévue")
    finally:
        llm.end_warmup()


def _try_warm_up() -> None:
    """Essaie plusieurs fois ; un délai long déjà dépassé n'est pas retenté."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return warm_up(_logger.info)
        except llm.LLMUnavailableError as exc:
            _logger.warning("Échauffement, essai %d sur %d : %s", attempt, MAX_ATTEMPTS, exc)
            if isinstance(exc.__cause__, httpx.TimeoutException):
                break
        if attempt < MAX_ATTEMPTS:
            time.sleep(RETRY_DELAY_S)
    _logger.error("Échauffement abandonné : la première demande chargera le modèle.")
