"""Construction du graphe LangGraph et exécution des demandes."""
from __future__ import annotations

import logging
import sqlite3
from threading import Lock
from typing import Any

import app.tools  # noqa: F401 - enregistre les outils
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agents.approval import approval_node, route_after_approval, route_after_risk_gate
from app.agents.clarifier import clarifier_node, route_after_clarifier
from app.agents.planner import planner_node
from app.agents.risk_gate import risk_gate_node
from app.agents.router import route_after_router, router_node
from app.agents.summarizer import summarizer_node
from app.agents.workers import get_step, next_step_id
from app.agents.workers.crm_agent import crm_agent_node
from app.agents.workers.email_agent import email_agent_node
from app.agents.workers.report_agent import report_agent_node
from app.agents.workers.task_agent import task_agent_node
from app.config import get_settings
from app.db.models import Request
from app.db.requests import update_request
from app.db.session import session_scope
from app.notifications import notify
from app.state import AgentState

_logger = logging.getLogger("agent.graph")
_graphs: dict[str, tuple[CompiledStateGraph, Any]] = {}
_graphs_lock = Lock()
POOL_TIMEOUT_S = 10

WORKERS = {"task_agent": task_agent_node, "crm_agent": crm_agent_node,
           "email_agent": email_agent_node, "report_agent": report_agent_node}
WORKERS_BY_PREFIX = {"tasks": "task_agent", "crm": "crm_agent", "email": "email_agent",
                     "reports": "report_agent"}
STATE_TYPES = [("app.schemas", name) for name in
               ("Intent", "Entities", "IntentType", "Plan", "Step", "Risk")]


def dispatcher_node(state: AgentState) -> dict:
    """Choisit la prochaine étape exécutable du plan."""
    step_id = next_step_id(state["plan"])
    if step_id is not None:
        update_request(state["request_id"], status="running")
    return {"current_step": step_id}


def route_after_dispatcher(state: AgentState) -> str:
    """Vers l'agent métier désigné par le préfixe de l'outil, sinon vers la synthèse."""
    if state["current_step"] is None:
        return "summarizer"
    tool = get_step(state["plan"], state["current_step"]).tool
    return WORKERS_BY_PREFIX[tool.split(".", 1)[0]]


def build_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Assemble les nœuds et les arêtes des sections 7.2 et 7.3."""
    graph = StateGraph(AgentState)
    graph.add_node("router", router_node)
    graph.add_node("clarifier", clarifier_node)
    graph.add_node("planner", planner_node)
    graph.add_node("risk_gate", risk_gate_node)
    graph.add_node("approval", approval_node)
    graph.add_node("dispatcher", dispatcher_node)
    for name, node in WORKERS.items():
        graph.add_node(name, node)
        graph.add_edge(name, "dispatcher")
    graph.add_node("summarizer", summarizer_node)
    graph.add_edge(START, "router")
    graph.add_conditional_edges("router", route_after_router, ["clarifier", "planner", "summarizer"])
    graph.add_conditional_edges("clarifier", route_after_clarifier, ["clarifier", "router"])
    graph.add_edge("planner", "risk_gate")
    graph.add_conditional_edges("risk_gate", route_after_risk_gate, ["approval", "dispatcher"])
    graph.add_conditional_edges("approval", route_after_approval, ["dispatcher", "summarizer"])
    graph.add_conditional_edges("dispatcher", route_after_dispatcher, [*WORKERS, "summarizer"])
    graph.add_edge("summarizer", END)
    return graph.compile(checkpointer=checkpointer)


def _open_pool(conninfo: str) -> Any:
    """Ouvre les connexions PostgreSQL du checkpointer.

    Chaque connexion est vérifiée avant usage : celle qu'une veille du PC ou un redémarrage de la base
    a coupée est remplacée. Rien n'est rejoué : seule la connexion est refaite, jamais une étape.
    """
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    return ConnectionPool(conninfo, min_size=1, max_size=4, open=True, timeout=POOL_TIMEOUT_S,
                          check=ConnectionPool.check_connection,
                          kwargs={"autocommit": True, "row_factory": dict_row})


def make_checkpointer() -> tuple[BaseCheckpointSaver, Any]:
    """Crée le checkpointer persistant adossé à la base configurée, et sa connexion."""
    url = get_settings().database_url
    serde = JsonPlusSerializer(allowed_msgpack_modules=STATE_TYPES)
    if url.startswith("sqlite:///"):
        path = url.removeprefix("sqlite:///") + ".checkpoints"
        conn = sqlite3.connect(path, check_same_thread=False)
        saver = SqliteSaver(conn, serde=serde)
    else:
        from langgraph.checkpoint.postgres import PostgresSaver

        conn = _open_pool(url.replace("+psycopg", ""))
        saver = PostgresSaver(conn, serde=serde)
    saver.setup()
    return saver, conn


def get_graph() -> CompiledStateGraph:
    """Renvoie le graphe compilé pour la base configurée (créé une fois)."""
    url = get_settings().database_url
    with _graphs_lock:
        if url not in _graphs:
            saver, conn = make_checkpointer()
            _graphs[url] = (build_graph(saver), conn)
        return _graphs[url][0]


def check_checkpointer() -> None:
    """Lit l'état sauvegardé comme le ferait une demande ; lève une erreur s'il est injoignable."""
    get_graph().checkpointer.get_tuple(_config("health"))


def close_graphs() -> None:
    """Ferme les connexions des checkpointers (arrêt de l'application)."""
    for _, conn in _graphs.values():
        conn.close()
    _graphs.clear()


def _config(request_id: str) -> dict:
    """Configuration LangGraph : le fil est l'identifiant de la demande."""
    return {"configurable": {"thread_id": request_id}}


def _initial_state(request_id: str) -> AgentState:
    """État de départ construit à partir de la ligne `requests`."""
    with session_scope() as db:
        row = db.get(Request, request_id)
        return AgentState(request_id=row.id, channel=row.channel, user_id=row.user_id,
                          raw_message=row.raw_message, history=[], intent=None, plan=None,
                          current_step=None, pending_approvals=[], results=[], error=None,
                          final_answer=None)


def _invoke(request_id: str, payload: AgentState | Command) -> None:
    """Lance ou reprend le graphe ; toute panne imprévue clôt la demande en échec."""
    try:
        get_graph().invoke(payload, _config(request_id))
    except Exception as exc:  # noqa: BLE001 - la tâche de fond ne doit jamais mourir en silence
        _logger.exception("Échec de la demande %s", request_id)
        update_request(request_id, status="failed",
                       final_answer=f"Erreur interne pendant le traitement : {exc}")
    _notify(request_id)


def _notify(request_id: str) -> None:
    """Avis Slack ; aucune panne ne doit toucher la demande, déjà enregistrée."""
    try:
        notify(request_id)
    except Exception:  # noqa: BLE001 - un avis est facultatif
        _logger.exception("Avis non publié pour la demande %s", request_id)


def start_request(request_id: str) -> None:
    """Exécute le graphe pour une nouvelle demande, jusqu'à la fin ou une pause."""
    _invoke(request_id, _initial_state(request_id))


def resume_request(request_id: str, value: object) -> None:
    """Reprend une demande en pause (réponse de clarification ou décision)."""
    _invoke(request_id, Command(resume=value))


def get_state_values(request_id: str) -> dict:
    """Valeurs de l'état sauvegardé d'une demande (vide si inconnue)."""
    return dict(get_graph().get_state(_config(request_id)).values)


def pending_question(request_id: str) -> str | None:
    """Question de clarification en attente de réponse, s'il y en a une."""
    for item in get_graph().get_state(_config(request_id)).interrupts:
        if isinstance(item.value, dict) and item.value.get("type") == "clarification":
            return item.value["question"]
    return None
