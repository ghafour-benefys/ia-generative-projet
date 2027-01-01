"""Envoi d'un email par SMTP chiffré, en une seule tentative."""
from __future__ import annotations

import smtplib
import ssl
from contextlib import suppress
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from app.connectors.http import CHECK_FIRST
from app.errors import ToolExecutionError, UncertainOutcomeError

REFUSED = (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError,
           smtplib.SMTPNotSupportedError)


@dataclass(frozen=True)
class SmtpMailer:
    """Compte d'envoi."""

    host: str
    port: int
    security: str
    user: str
    password: str
    sender: str
    timeout_s: float

    def _connect(self) -> smtplib.SMTP:
        """Connexion chiffrée et authentifiée ; tout échec ici précède l'envoi."""
        context, server = ssl.create_default_context(), None
        try:
            if self.security == "ssl":
                server = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout_s, context=context)
            else:
                server = smtplib.SMTP(self.host, self.port, timeout=self.timeout_s)
                server.starttls(context=context)
            server.login(self.user, self.password)
            return server
        except (OSError, smtplib.SMTPException) as exc:
            if server is not None:
                server.close()
            if isinstance(exc, smtplib.SMTPAuthenticationError):
                raise ToolExecutionError("SMTP : identifiants refusés, email non envoyé") from exc
            raise ToolExecutionError("SMTP : connexion impossible, email non envoyé") from exc

    def check(self) -> None:
        """Vérifie la connexion et les identifiants, sans rien envoyer."""
        server = self._connect()
        with suppress(OSError, smtplib.SMTPException):
            server.quit()
        server.close()

    def new_id(self) -> str:
        """Identifiant (`Message-ID`) d'un nouveau message."""
        return make_msgid(domain=self.sender.rsplit("@", 1)[-1])

    def send(self, message_id: str, to: str, subject: str, body: str) -> None:
        """Envoie le message ; en cas de coupure pendant l'envoi, le résultat est dit inconnu."""
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = self.sender, to, subject
        message["Date"], message["Message-ID"] = formatdate(localtime=True), message_id
        if len(message["To"].addresses) != 1:
            raise ToolExecutionError("SMTP : un seul destinataire par email, email non envoyé")
        message.set_content(body)
        server = self._connect()
        try:
            server.send_message(message)
        except REFUSED as exc:
            raise ToolExecutionError("SMTP : message refusé par le serveur, email non envoyé") from exc
        except (OSError, smtplib.SMTPException) as exc:
            raise UncertainOutcomeError(f"SMTP : {CHECK_FIRST}") from exc
        else:
            with suppress(OSError, smtplib.SMTPException):  # le message est déjà accepté
                server.quit()
        finally:
            server.close()
