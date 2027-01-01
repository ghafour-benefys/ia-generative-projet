"""Lecture des variables d'environnement."""
from __future__ import annotations

import os
from dataclasses import dataclass


TRUE_VALUES = ("true", "1", "oui")
FALSE_VALUES = ("false", "0", "non", "")
SIMULATED = "simulated"
CONNECTOR_FLAGS = ("EMAIL_CONNECTOR", "TASKS_CONNECTOR", "CRM_CONNECTOR", "NOTIFY_CONNECTOR")


def force_simulated() -> None:
    """Impose les données simulées à ce processus : scripts de mesure et de démonstration automatique."""
    os.environ.update({name: SIMULATED for name in CONNECTOR_FLAGS})


def _choice(name: str, *allowed: str) -> str:
    """Valeur d'une liste fermée, la première par défaut ; une faute de frappe est signalée."""
    value = os.environ.get(name, "").strip().lower() or allowed[0]
    if value not in allowed:
        raise ValueError(f"{name} : valeur inconnue {value!r} (attendu : {' | '.join(allowed)})")
    return value


def _flag(name: str) -> bool:
    """Option oui/non, désactivée par défaut ; une faute de frappe est signalée, jamais ignorée."""
    value = os.environ.get(name, "").strip().lower()
    if value not in TRUE_VALUES + FALSE_VALUES:
        raise ValueError(f"{name} : valeur inconnue {value!r} (attendu : true | false)")
    return value in TRUE_VALUES


@dataclass(frozen=True)
class Settings:
    """Configuration de l'application, issue de l'environnement."""

    llm_backend: str
    ollama_url: str
    llm_model: str
    llm_timeout_s: float
    llm_load_timeout_s: float
    llm_num_ctx: int
    llm_keep_alive: str
    database_url: str
    reports_dir: str
    internal_email_domain: str
    approval_timeout_hours: int
    confidence_threshold: float
    imap_host: str
    imap_user: str
    imap_password: str
    webhook_token: str
    user_tokens: str
    role_separation: bool
    api_url: str
    email_connector: str
    tasks_connector: str
    crm_connector: str
    notify_connector: str
    connector_timeout_s: float
    smtp_host: str
    smtp_port: int
    smtp_security: str
    smtp_user: str
    smtp_password: str
    smtp_from: str
    gmail_address: str
    gmail_app_password: str
    slack_bot_token: str
    slack_channel: str
    trello_key: str
    trello_token: str
    trello_board_id: str
    trello_list_a_faire: str
    trello_list_en_cours: str
    trello_list_termine: str
    hubspot_token: str
    hubspot_status_property: str

    @property
    def imap_enabled(self) -> bool:
        """Indique si le canal email IMAP est configuré."""
        return bool(self.imap_host and self.imap_user and self.imap_password)


def get_settings() -> Settings:
    """Construit la configuration à partir des variables d'environnement."""
    env = os.environ.get
    return Settings(
        llm_backend=env("LLM_BACKEND", "ollama").lower(),
        ollama_url=env("OLLAMA_URL", "http://localhost:11434"),
        llm_model=env("LLM_MODEL", ""),
        llm_timeout_s=float(env("LLM_TIMEOUT_S", "120")),
        llm_load_timeout_s=float(env("LLM_LOAD_TIMEOUT_S", "600")),
        llm_num_ctx=int(env("LLM_NUM_CTX", "4096")),
        llm_keep_alive=env("LLM_KEEP_ALIVE", "30m"),
        database_url=env("DATABASE_URL", "sqlite:///./data/agent.db"),
        reports_dir=env("REPORTS_DIR", "./data/reports"),
        internal_email_domain=env("INTERNAL_EMAIL_DOMAIN", "exemple.com").lower(),
        approval_timeout_hours=int(env("APPROVAL_TIMEOUT_HOURS", "24")),
        confidence_threshold=float(env("CONFIDENCE_THRESHOLD", "0.6")),
        imap_host=env("IMAP_HOST", ""),
        imap_user=env("IMAP_USER", ""),
        imap_password=env("IMAP_PASSWORD", ""),
        webhook_token=env("WEBHOOK_TOKEN", ""),
        user_tokens=env("USER_TOKENS", ""),
        role_separation=_flag("ROLE_SEPARATION"),
        api_url=env("API_URL", "http://localhost:8000"),
        email_connector=_choice("EMAIL_CONNECTOR", SIMULATED, "smtp", "gmail"),
        tasks_connector=_choice("TASKS_CONNECTOR", SIMULATED, "trello"),
        crm_connector=_choice("CRM_CONNECTOR", SIMULATED, "hubspot"),
        notify_connector=_choice("NOTIFY_CONNECTOR", SIMULATED, "slack"),
        connector_timeout_s=float(env("CONNECTOR_TIMEOUT_S") or "8"),
        smtp_host=env("SMTP_HOST", ""),
        smtp_port=int(env("SMTP_PORT") or "587"),
        smtp_security=_choice("SMTP_SECURITY", "starttls", "ssl"),
        smtp_user=env("SMTP_USER", ""),
        smtp_password=env("SMTP_PASSWORD", ""),
        smtp_from=env("SMTP_FROM", ""),
        gmail_address=env("GMAIL_ADDRESS", "").strip(),
        gmail_app_password="".join(env("GMAIL_APP_PASSWORD", "").split()),  # Google l'affiche avec des espaces
        slack_bot_token=env("SLACK_BOT_TOKEN", ""),
        slack_channel=env("SLACK_CHANNEL", ""),
        trello_key=env("TRELLO_KEY", ""),
        trello_token=env("TRELLO_TOKEN", ""),
        trello_board_id=env("TRELLO_BOARD_ID", ""),
        trello_list_a_faire=env("TRELLO_LIST_A_FAIRE", ""),
        trello_list_en_cours=env("TRELLO_LIST_EN_COURS", ""),
        trello_list_termine=env("TRELLO_LIST_TERMINE", ""),
        hubspot_token=env("HUBSPOT_TOKEN", ""),
        hubspot_status_property=env("HUBSPOT_STATUS_PROPERTY") or "hs_lead_status",
    )
