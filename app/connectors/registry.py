"""Choix du connecteur de chaque domaine d'après la configuration ; `None` : base simulée."""
from __future__ import annotations

from app.config import SIMULATED, Settings, get_settings
from app.connectors.http import HttpConnector
from app.connectors.hubspot import API as HUBSPOT_API
from app.connectors.hubspot import HubSpotCrm
from app.connectors.smtp import SmtpMailer
from app.connectors.trello import API as TRELLO_API
from app.connectors.trello import TrelloTasks
from app.errors import ToolExecutionError

REQUIRED = {
    "smtp": ("smtp_host", "smtp_user", "smtp_password", "smtp_from"),
    "trello": ("trello_key", "trello_token", "trello_board_id", "trello_list_a_faire",
               "trello_list_en_cours", "trello_list_termine"),
    "hubspot": ("hubspot_token", "hubspot_status_property"),
}


def _missing(connector: str, settings: Settings) -> list[str]:
    """Noms des variables obligatoires laissées vides."""
    return [name.upper() for name in REQUIRED.get(connector, ()) if not getattr(settings, name)]


def _enabled(connector: str, settings: Settings) -> bool:
    """Vrai pour un service réel complet ; un service incomplet ne retombe jamais sur la base simulée."""
    if connector == SIMULATED:
        return False
    missing = _missing(connector, settings)
    if missing:
        raise ToolExecutionError(f"Connecteur {connector} incomplet : {', '.join(missing)} à renseigner")
    return True


def email_client() -> SmtpMailer | None:
    """Compte d'envoi réel, ou `None` si l'envoi est simulé."""
    s = get_settings()
    if not _enabled(s.email_connector, s):
        return None
    return SmtpMailer(s.smtp_host, s.smtp_port, s.smtp_security, s.smtp_user, s.smtp_password,
                      s.smtp_from, s.connector_timeout_s)


def tasks_client() -> TrelloTasks | None:
    """Tableau Trello, ou `None` si les tâches sont simulées."""
    s = get_settings()
    if not _enabled(s.tasks_connector, s):
        return None
    header = f'OAuth oauth_consumer_key="{s.trello_key}", oauth_token="{s.trello_token}"'
    lists = {"a_faire": s.trello_list_a_faire, "en_cours": s.trello_list_en_cours,
             "termine": s.trello_list_termine}
    return TrelloTasks(HttpConnector("Trello", TRELLO_API, header, s.connector_timeout_s),
                       s.trello_board_id, lists)


def crm_client() -> HubSpotCrm | None:
    """Contacts HubSpot, ou `None` si le CRM est simulé."""
    s = get_settings()
    if not _enabled(s.crm_connector, s):
        return None
    http = HttpConnector("HubSpot", HUBSPOT_API, f"Bearer {s.hubspot_token}", s.connector_timeout_s)
    return HubSpotCrm(http, s.hubspot_status_property)


def connector_status() -> dict[str, dict[str, str]]:
    """État de configuration de chaque domaine, sans secret et sans appel aux services."""
    s = get_settings()
    modes = {"email": s.email_connector, "tasks": s.tasks_connector, "crm": s.crm_connector}
    return {domain: {"mode": mode, "state": "incomplete" if _missing(mode, s) else "configured"}
            for domain, mode in modes.items()}
