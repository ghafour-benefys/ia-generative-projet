"""Messages dans un canal Slack, avec le jeton d'un bot (droit `chat:write`)."""
from __future__ import annotations

from app.connectors.http import HttpConnector
from app.errors import ToolExecutionError

API = "https://slack.com"
ERRORS = {"invalid_auth": "jeton refusé", "not_authed": "jeton refusé", "token_revoked": "jeton révoqué",
          "missing_scope": "droit « chat:write » manquant", "channel_not_found": "canal introuvable",
          "not_in_channel": "le bot n'est pas membre du canal", "is_archived": "canal archivé"}


class SlackChannel:
    """Canal unique, fixé par la configuration."""

    def __init__(self, http: HttpConnector, channel: str) -> None:
        self._http, self._channel = http, channel

    def _call(self, method: str, *, writes: bool = False, **body: str) -> None:
        """Appelle Slack, qui répond 200 même en cas de refus : seul le champ `ok` fait foi."""
        answer = self._http.call("POST", f"/api/{method}", writes=writes, json=body)
        if not isinstance(answer, dict) or not answer.get("ok"):
            code = str(answer.get("error")) if isinstance(answer, dict) else "réponse illisible"
            raise ToolExecutionError(f"Slack : {ERRORS.get(code, code)}")

    def post(self, text: str) -> None:
        """Publie un message, en une seule tentative."""
        self._call("chat.postMessage", writes=True, channel=self._channel, text=text)

    def check(self) -> None:
        """Vérifie le jeton sans rien publier."""
        self._call("auth.test")
