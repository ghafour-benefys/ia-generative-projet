"""Authentification de démonstration (section 16) : un jeton par utilisateur, deux rôles."""
from __future__ import annotations

import hmac
from typing import NamedTuple

from fastapi import Header, HTTPException

from app.config import get_settings

ROLE_USER = "utilisateur"
ROLE_VALIDATOR = "validateur"
ROLES = (ROLE_USER, ROLE_VALIDATOR)


class User(NamedTuple):
    """Utilisateur reconnu par son jeton."""

    user_id: str
    role: str


def parse_users(raw: str) -> dict[str, User]:
    """Lit `identifiant:role:jeton` séparés par des virgules ; les entrées mal formées sont ignorées."""
    users: dict[str, User] = {}
    for entry in raw.split(","):
        parts = [part.strip() for part in entry.split(":", 2)]
        if len(parts) == 3 and all(parts) and parts[1] in ROLES:
            users[parts[2]] = User(parts[0], parts[1])
    return users


def authenticate(token: str | None) -> User:
    """Utilisateur porteur du jeton ; 401 si le jeton est absent, inconnu ou si aucun n'est configuré."""
    for known, user in parse_users(get_settings().user_tokens).items():
        if token and hmac.compare_digest(token.encode(), known.encode()):
            return user
    raise HTTPException(status_code=401, detail="Jeton utilisateur absent ou inconnu (en-tête X-User-Token)")


def require_validator(x_user_token: str | None = Header(default=None)) -> User:
    """Dépendance FastAPI : seul un utilisateur au rôle `validateur` peut décider."""
    user = authenticate(x_user_token)
    if user.role != ROLE_VALIDATOR:
        raise HTTPException(status_code=403, detail="Le rôle « validateur » est requis pour décider")
    return user
