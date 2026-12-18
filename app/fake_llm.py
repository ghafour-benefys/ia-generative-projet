"""LLM simulé : réponses fixes scriptées pour les tests."""
from __future__ import annotations

import json

from pydantic import BaseModel

Scripted = str | dict | BaseModel


class FakeLLM:
    """Client simulé renvoyant, dans l'ordre, les réponses fournies."""

    def __init__(self, responses: list[Scripted] | None = None) -> None:
        self._responses: list[Scripted] = list(responses or [])
        self.calls: list[list[dict]] = []

    def chat(self, messages: list[dict], schema: dict) -> str:
        """Renvoie la prochaine réponse scriptée."""
        self.calls.append(messages)
        if not self._responses:
            raise AssertionError(f"FakeLLM : aucune réponse prévue pour {schema.get('title')}")
        return _to_text(self._responses.pop(0))

    def is_available(self) -> bool:
        """Le modèle simulé est toujours disponible."""
        return True


def _to_text(response: Scripted) -> str:
    """Convertit une réponse scriptée en texte JSON."""
    if isinstance(response, BaseModel):
        return response.model_dump_json()
    if isinstance(response, dict):
        return json.dumps(response, ensure_ascii=False)
    return response
