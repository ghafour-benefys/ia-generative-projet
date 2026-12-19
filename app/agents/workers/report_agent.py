"""Agent rapports : agrège les données en lecture seule et rédige un commentaire."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.agents.workers import ToolNotAllowedError, describe_tools, is_allowed, run_step
from app.db.audit import llm_logger
from app.llm import LLMOutputError, LLMUnavailableError, call_structured
from app.prompts import format_history, load_prompt, wrap_context
from app.schemas import ReportCommentary, Step
from app.state import AgentState
from app.tools.base import execute

READ_TOOLS = ("tasks.list", "crm.search", "crm.get")
ALLOWED_TOOLS = ("reports.",) + READ_TOOLS


def read_data(state: AgentState, tool: str, args: dict, db: Session) -> dict:
    """Appelle un outil de lecture ; tout autre outil est refusé."""
    if not is_allowed(tool, READ_TOOLS):
        raise ToolNotAllowedError(f"{tool} : l'agent rapports est en lecture seule")
    return execute(tool, args, db, request_id=state["request_id"])


def gather_figures(state: AgentState, report_type: object, db: Session) -> dict:
    """Chiffres clés lus dans les données métier pour nourrir le commentaire."""
    if report_type == "ventes":
        contacts = read_data(state, "crm.search", {"record_type": "contact", "query": ""}, db)
        return {"contacts": contacts["count"]}
    tasks = read_data(state, "tasks.list", {}, db)
    done = sum(1 for task in tasks["tasks"] if task["status"] == "termine")
    return {"taches": tasks["count"], "taches_terminees": done}


def add_commentary(state: AgentState, step: Step, args: dict, db: Session) -> dict:
    """Ajoute au rapport un commentaire rédigé par le LLM (facultatif)."""
    if step.tool != "reports.generate" or args.get("commentary"):
        return args
    context = {"report_type": args.get("report_type"), "period_start": args.get("period_start"),
               "period_end": args.get("period_end"),
               "chiffres": gather_figures(state, args.get("report_type"), db)}
    user = f"{wrap_context(context)}\n{format_history(state['raw_message'], state['history'])}"
    system = load_prompt("report_agent", outils=describe_tools(ALLOWED_TOOLS))
    try:
        commentary = call_structured(system, user, ReportCommentary,
                                     logger=llm_logger(state["request_id"], "report_agent", db))
    except (LLMOutputError, LLMUnavailableError):
        return args
    return {**args, "commentary": commentary.commentary}


def report_agent_node(state: AgentState) -> dict:
    """Exécute l'étape courante : `reports.*`, plus la lecture de `tasks` et `crm`."""
    return run_step(state, ALLOWED_TOOLS, prepare=add_commentary)
