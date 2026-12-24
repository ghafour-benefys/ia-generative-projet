"""Lecture des variables d'environnement."""
from __future__ import annotations

import os
from dataclasses import dataclass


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
    api_url: str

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
        api_url=env("API_URL", "http://localhost:8000"),
    )
