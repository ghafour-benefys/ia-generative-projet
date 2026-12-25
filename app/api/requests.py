"""Routes des demandes : soumission, état, réponse à une clarification."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.display import build_display
from app.auth import ROLE_VALIDATOR, User, is_same_user, request_author
from app.db.models import Request
from app.db.requests import create_request, update_request
from app.db.session import session_scope
from app.graph import pending_question, resume_request, start_request

router = APIRouter(tags=["requests"])


class RequestIn(BaseModel):
    """Corps de `POST /requests`."""

    message: str = Field(min_length=1, max_length=4000)
    channel: Literal["chat", "email", "webhook"] = "chat"
    user_id: str = Field(default="anonyme", min_length=1)


class ReplyIn(BaseModel):
    """Corps de `POST /requests/{id}/reply`."""

    message: str = Field(min_length=1, max_length=4000)


def submit_request(message: str, channel: str, user_id: str, background: BackgroundTasks) -> str:
    """Enregistre la demande et lance le graphe en tâche de fond."""
    request_id = create_request(message, channel, user_id)
    background.add_task(start_request, request_id)
    return request_id


def _load(request_id: str) -> Request:
    """Charge une demande ou répond 404."""
    with session_scope() as db:
        row = db.get(Request, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    return row


def request_summary(row: Request) -> dict:
    """Forme courte : identifiant, statut, question ou réponse éventuelles."""
    question = pending_question(row.id) if row.status == "clarifying" else None
    return {"request_id": row.id, "status": row.status, "question": question,
            "answer": row.final_answer}


def request_detail(row: Request) -> dict:
    """État complet : intention, plan, résultats, statut, et le bloc `display` destiné à l'écran."""
    steps = (row.plan or {}).get("steps", [])
    results = [{"step_id": s["id"], "tool": s["tool"], "status": s["status"], "result": s["result"]}
               for s in steps if s["status"] != "pending"]
    with session_scope() as db:
        display = build_display(db, row)
    return {**request_summary(row), "channel": row.channel, "user_id": row.user_id,
            "raw_message": row.raw_message, "intent": row.intent, "plan": row.plan,
            "results": results, "display": display, "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat()}


@router.post("/requests", status_code=202)
def post_request(body: RequestIn, background: BackgroundTasks,
                 author: User | None = Depends(request_author)) -> dict:
    """Soumet une demande ; le traitement se poursuit en tâche de fond."""
    user_id = author.user_id if author else body.user_id
    request_id = submit_request(body.message, body.channel, user_id, background)
    return request_summary(_load(request_id))


@router.get("/requests/{request_id}")
def get_request(request_id: str) -> dict:
    """Renvoie l'état complet d'une demande."""
    return request_detail(_load(request_id))


@router.post("/requests/{request_id}/reply", status_code=202)
def post_reply(request_id: str, body: ReplyIn, background: BackgroundTasks,
               author: User | None = Depends(request_author)) -> dict:
    """Répond à la question de clarification et relance le graphe."""
    row = _load(request_id)
    if author and author.role == ROLE_VALIDATOR and not is_same_user(author.user_id, row.user_id):
        raise HTTPException(status_code=403, detail="Séparation des rôles : un validateur ne peut pas "
                                                    "compléter la demande d'un autre")
    if row.status != "clarifying":
        raise HTTPException(status_code=409, detail="Cette demande n'attend pas de réponse")
    update_request(request_id, status="received")
    background.add_task(resume_request, request_id, body.message)
    return request_summary(_load(request_id))
