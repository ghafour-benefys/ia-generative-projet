"""Routes des intégrations : état de configuration et essai de connexion, sans jamais montrer un secret."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.auth import User, require_validator
from app.connectors import registry
from app.errors import ToolError

router = APIRouter(tags=["integrations"])

CLIENTS = {"gmail": registry.email_client, "smtp": registry.email_client, "slack": registry.notify_client,
           "trello": registry.tasks_client, "hubspot": registry.crm_client}


@router.get("/integrations")
def list_integrations() -> list[dict]:
    """Chaque service : `off`, `incomplete` (avec les variables manquantes) ou `configured`."""
    return registry.integrations()


@router.post("/integrations/{key}/test")
def test_integration(key: str, _: User = Depends(require_validator)) -> dict:
    """Se connecte au service avec ses identifiants ; rien n'est envoyé ni modifié."""
    if key not in CLIENTS:
        raise HTTPException(status_code=404, detail="Aucun essai pour ce service")
    state = next(item["state"] for item in registry.integrations() if item["key"] == key)
    if state == "off":
        return {"ok": False, "message": "Service non activé dans .env"}
    try:
        CLIENTS[key]().check()
    except ToolError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": "Connexion réussie"}
