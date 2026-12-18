"""Canal webhook : entrée depuis un système tiers, protégée par un jeton partagé."""
from __future__ import annotations

import hmac

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from pydantic import BaseModel, Field

from app.api.requests import submit_request
from app.config import get_settings

router = APIRouter(tags=["webhooks"])


class WebhookIn(BaseModel):
    """Corps de `POST /webhooks/inbound`."""

    message: str = Field(min_length=1, max_length=4000)
    user_id: str = Field(default="webhook", min_length=1)


def check_token(token: str | None) -> None:
    """Refuse l'appel si le jeton est absent, faux ou non configuré."""
    expected = get_settings().webhook_token
    if not expected or token is None or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Jeton de webhook invalide")


@router.post("/webhooks/inbound", status_code=202)
def inbound(body: WebhookIn, background: BackgroundTasks,
            x_webhook_token: str | None = Header(default=None)) -> dict:
    """Crée une demande ; si un champ manque, elle attend dans l'interface."""
    check_token(x_webhook_token)
    return {"request_id": submit_request(body.message, "webhook", body.user_id, background)}
