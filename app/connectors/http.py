"""Appels HTTP des connecteurs : délai borné, erreurs claires, jamais de nouvel essai automatique."""
from __future__ import annotations

import httpx

from app.errors import ToolExecutionError, UncertainOutcomeError

TRANSPORT: httpx.BaseTransport | None = None  # remplacé par un `httpx.MockTransport` dans les tests
CHECK_FIRST = "résultat inconnu, l'action a peut-être eu lieu : vérifier dans le service avant de recommencer"


class RecordNotFoundError(ToolExecutionError):
    """Le service ne connaît pas l'enregistrement demandé."""


class HttpConnector:
    """Client d'un service. Les identifiants vont dans les en-têtes, jamais dans l'adresse (journaux)."""

    def __init__(self, service: str, base_url: str, authorization: str, timeout_s: float) -> None:
        self.service = service
        self._options = {"base_url": base_url, "headers": {"Authorization": authorization},
                         "timeout": timeout_s}

    def call(self, method: str, path: str, *, writes: bool = False, **kwargs: object) -> object:
        """Un seul appel ; `writes` signale un appel qui modifie le service."""
        try:
            with httpx.Client(transport=TRANSPORT, **self._options) as client:
                response = client.request(method, path, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ToolExecutionError(f"{self.service} injoignable : rien n'a été fait") from exc
        except httpx.HTTPError as exc:
            if writes:
                raise UncertainOutcomeError(f"{self.service} : {CHECK_FIRST}") from exc
            raise ToolExecutionError(f"{self.service} ne répond pas") from exc
        self._check(response, writes)
        return self._body(response, writes)

    def _check(self, response: httpx.Response, writes: bool) -> None:
        """Traduit un code d'erreur HTTP."""
        code = response.status_code
        if response.is_success:
            return
        if code in (401, 403):
            raise ToolExecutionError(f"{self.service} : accès refusé ({code}), vérifier les identifiants")
        if code == 404:
            raise RecordNotFoundError(f"{self.service} : enregistrement introuvable")
        if code == 429:
            raise ToolExecutionError(f"{self.service} : trop d'appels (429), réessayer plus tard")
        if code >= 500 and writes:
            raise UncertainOutcomeError(f"{self.service} : erreur {code}, {CHECK_FIRST}")
        raise ToolExecutionError(f"{self.service} : demande refusée ({code}), champ ou valeur non accepté")

    def _body(self, response: httpx.Response, writes: bool) -> object:
        """Contenu JSON de la réponse, ou `None` si elle est vide."""
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            error = UncertainOutcomeError if writes else ToolExecutionError
            raise error(f"{self.service} : réponse illisible") from exc
