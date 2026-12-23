"""Couche LLM : client Ollama et appel structuré avec relance."""
from __future__ import annotations

import time
from typing import Callable, Protocol, TypeVar

import httpx
import ollama
from pydantic import BaseModel, ValidationError

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)
EventLogger = Callable[[str, dict, int], None]
# Plafond de jetons générés par agent, identifié par le schéma de sa sortie.
MAX_OUTPUT_TOKENS = {"Intent": 300, "ClarificationQuestion": 120, "Plan": 500,
                     "FinalAnswer": 300, "EmailContent": 1000, "ReportCommentary": 400}
DEFAULT_MAX_OUTPUT_TOKENS = 600
UNAVAILABLE = "Ollama indisponible"
TRUNCATED = "a atteint le plafond de"


class LLMOutputError(Exception):
    """Le modèle n'a pas produit de sortie valide malgré les relances."""


class LLMUnavailableError(Exception):
    """Le service du modèle est injoignable ou a renvoyé une erreur."""


def timeout_message() -> str:
    """Texte de l'erreur quand le modèle ne répond pas dans le délai configuré."""
    return (f"{UNAVAILABLE} : le modèle n'a pas répondu en "
            f"{get_settings().llm_timeout_s:g} s (délai dépassé)")


def max_output_tokens(schema: dict) -> int:
    """Plafond de jetons générés pour l'agent désigné par ce schéma."""
    return MAX_OUTPUT_TOKENS.get(schema.get("title", ""), DEFAULT_MAX_OUTPUT_TOKENS)


def truncated_message(schema: dict) -> str:
    """Texte de l'erreur quand la génération est arrêtée par le plafond de jetons."""
    return (f"la réponse du modèle {TRUNCATED} {max_output_tokens(schema)} jetons "
            "sans se terminer")


class LLMClient(Protocol):
    """Interface minimale d'un client de modèle."""

    def chat(self, messages: list[dict], schema: dict) -> str:
        """Renvoie le texte produit pour ces messages, contraint par le schéma."""

    def is_available(self) -> bool:
        """Indique si le modèle peut répondre."""


class OllamaClient:
    """Client du service Ollama local avec sortie JSON contrainte."""

    def __init__(self) -> None:
        settings = get_settings()
        self._model = settings.llm_model
        self._num_ctx = settings.llm_num_ctx
        self._keep_alive = settings.llm_keep_alive
        self._client = ollama.Client(host=settings.ollama_url, timeout=settings.llm_timeout_s)

    def chat(self, messages: list[dict], schema: dict) -> str:
        """Appelle `/api/chat` avec `format` = schéma JSON et température 0.

        `keep_alive` garde le modèle en mémoire entre deux demandes (défaut d'Ollama : 5 minutes).
        Une génération arrêtée par le plafond de jetons n'est pas relancée : la relance
        repartirait de la même sortie tronquée, sous le même plafond.
        """
        try:
            response = self._client.chat(
                model=self._model,
                messages=messages,
                format=schema,
                options={"temperature": 0, "num_ctx": self._num_ctx,
                         "num_predict": max_output_tokens(schema)},
                keep_alive=self._keep_alive,
            )
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError(timeout_message()) from exc
        except (ollama.ResponseError, ConnectionError, OSError, httpx.HTTPError) as exc:
            raise LLMUnavailableError(f"{UNAVAILABLE} : {exc}") from exc
        if getattr(response, "done_reason", None) == "length":
            raise LLMOutputError(truncated_message(schema))
        return response.message.content or ""

    def is_available(self) -> bool:
        """Vérifie que le service Ollama répond."""
        try:
            self._client.list()
        except Exception:  # noqa: BLE001 - toute panne signifie « indisponible »
            return False
        return True


_client_override: LLMClient | None = None


def set_llm(client: LLMClient | None) -> None:
    """Impose un client (tests, évaluation) ; `None` rétablit le choix par défaut."""
    global _client_override
    _client_override = client


def get_llm() -> LLMClient:
    """Renvoie le client choisi par `LLM_BACKEND` (`fake` ou `ollama`)."""
    if _client_override is not None:
        return _client_override
    backend = get_settings().llm_backend
    if backend == "fake":
        from app.fake_llm import FakeLLM

        return FakeLLM()
    if backend == "ollama":
        return OllamaClient()
    raise ValueError(f"LLM_BACKEND inconnu : {backend!r} (attendu : fake | ollama)")


def call_structured(
    system: str,
    user: str,
    schema: type[T],
    max_retries: int = 2,
    *,
    client: LLMClient | None = None,
    logger: EventLogger | None = None,
) -> T:
    """Appelle le modèle en imposant le schéma JSON, valide, relance si invalide.

    Après l'appel initial et `max_retries` relances infructueuses,
    lève `LLMOutputError`.
    """
    llm = client or get_llm()
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    last_error = ""
    for attempt in range(max_retries + 1):
        started = time.perf_counter()
        raw = llm.chat(messages, schema.model_json_schema())
        duration_ms = int((time.perf_counter() - started) * 1000)
        try:
            result = schema.model_validate_json(raw)
        except ValidationError as exc:
            last_error = str(exc)
            _log(logger, "llm_retry", schema, attempt, duration_ms, error=last_error[:500])
            messages = messages + _retry_messages(raw, last_error)
            continue
        _log(logger, "llm_call", schema, attempt, duration_ms)
        return result
    raise LLMOutputError(
        f"Sortie invalide pour {schema.__name__} après {max_retries} relances : {last_error}"
    )


def _retry_messages(raw: str, error: str) -> list[dict]:
    """Construit les messages renvoyant au modèle sa réponse et l'erreur."""
    correction = (
        "Ta réponse précédente est invalide. Erreur de validation :\n"
        f"{error}\nRenvoie uniquement un objet JSON conforme au schéma."
    )
    return [{"role": "assistant", "content": raw}, {"role": "user", "content": correction}]


def _log(logger: EventLogger | None, event: str, schema: type[BaseModel],
         attempt: int, duration_ms: int, **extra: str) -> None:
    """Transmet un événement au journal si un enregistreur est fourni."""
    if logger is not None:
        logger(event, {"schema": schema.__name__, "attempt": attempt + 1, **extra}, duration_ms)
