"""Serveur de l'interface React : fichiers de la page et relais vers l'API.

Les jetons de `USER_TOKENS` restent dans ce processus. Le navigateur ne connaît que le nom des profils :
il envoie celui qui est choisi dans `X-Profile`, et le relais y associe le jeton attendu par l'API.
"""
from __future__ import annotations

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles

from app.auth import User, parse_users

DIST = Path(__file__).resolve().parent / "dist"
RELAYED = ("requests", "approvals", "audit", "indicators", "health", "integrations")
NO_PROFILE = "demo"
TIMEOUT_S = 30


def _api_url() -> str:
    """Adresse de l'API ; en IPv4, comme l'interface Streamlit (décision 118)."""
    return os.environ.get("API_URL", "http://127.0.0.1:8000").rstrip("/")


def _profiles() -> dict[str, tuple[User, str]]:
    """Profils de démonstration et leur jeton, par identifiant."""
    users = parse_users(os.environ.get("USER_TOKENS", ""))
    return {user.user_id: (user, token) for token, user in users.items()}


def _token(profile: str | None) -> str:
    """Jeton du profil choisi ; vide pour le profil sans jeton, 403 pour un profil inconnu."""
    profiles = _profiles()
    if profile in profiles:
        return profiles[profile][1]
    if profile == NO_PROFILE and not profiles:
        return ""
    raise HTTPException(status_code=403, detail="Profil absent ou inconnu (en-tête X-Profile)")


def create_app(transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """Application web ; `transport` permet aux tests de relayer vers une API en mémoire."""
    web = FastAPI(title="Interface de l'agent", docs_url=None, redoc_url=None, openapi_url=None)

    @web.get("/api/profiles")
    def list_profiles() -> list[dict]:
        """Identifiant et rôle des profils, jamais leur jeton."""
        known = [{"user_id": user.user_id, "role": user.role} for user, _ in _profiles().values()]
        return known or [{"user_id": NO_PROFILE, "role": None}]

    @web.api_route("/api/{path:path}", methods=["GET", "POST"])
    async def relay(path: str, request: Request) -> Response:
        """Transmet l'appel à l'API ; toute écriture exige un profil connu."""
        if path.split("/")[0] not in RELAYED or ".." in path:
            raise HTTPException(status_code=404, detail="Route inconnue")
        headers = {"Content-Type": "application/json"}
        if request.method == "POST":
            headers["X-User-Token"] = _token(request.headers.get("X-Profile"))
        try:
            # Certificats inutiles en « http:// » et lents à charger (décision 148) ; « https:// » reste vérifié.
            async with httpx.AsyncClient(transport=transport, base_url=_api_url(), timeout=TIMEOUT_S,
                                         verify=not _api_url().startswith("http://")) as client:
                answer = await client.request(request.method, f"/{path}", params=request.query_params,
                                              content=await request.body(), headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail="API injoignable") from exc
        return Response(answer.content, answer.status_code,
                        media_type=answer.headers.get("content-type", "application/json"))

    if DIST.is_dir():
        web.mount("/", StaticFiles(directory=DIST, html=True), name="page")
    return web


app = create_app()
