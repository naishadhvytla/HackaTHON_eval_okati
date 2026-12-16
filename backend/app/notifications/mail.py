"""Sending one email (SRS 6.2, 6.3).

SMTP is always encrypted: from the start on port 465, and by STARTTLS on any other port. A server
that cannot do that gets neither the password nor the message. The console and the file are for
development. Production accepts only SMTP, because the others show people's addresses.
"""

import asyncio
import logging
import smtplib
import ssl
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Final, Protocol

from pydantic import SecretStr

from app.config import ConfigurationError, Settings

TLS_PORT: Final = 465
_TIMEOUT_SECONDS: Final = 10  # for each of about ten steps
_DEVELOPMENT_SENDER: Final = "Dual Lens <no-reply@localhost>"

logger = logging.getLogger("dual_lens.mail")


@dataclass(frozen=True, slots=True, repr=False)
class Email:
    """It has no ``repr``, so an address cannot end up in a log."""

    to: str
    subject: str
    text: str


class UnsendableError(Exception):
    """This email can never be sent, however often it is tried."""


class Mailer(Protocol):
    async def send(self, email: Email) -> None:
        """Any exception means that it was not sent."""


def _message(email: Email, sender: str) -> EmailMessage:
    if any(mark in value for value in (email.to, email.subject) for mark in "\r\n"):
        msg = "a line break in a header of an email"
        raise UnsendableError(msg)
    if parseaddr(email.to)[1] != email.to or email.to.count("@") != 1:
        msg = "an email goes to exactly one address"
        raise UnsendableError(msg)
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email.to
    message["Subject"] = email.subject
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(email.text)
    return message


@dataclass(frozen=True, slots=True)
class ConsoleMailer:
    async def send(self, email: Email) -> None:
        logger.info("email to %s: %s\n%s", email.to, email.subject, email.text)


@dataclass(frozen=True, slots=True)
class FileMailer:
    folder: Path
    sender: str

    async def send(self, email: Email) -> None:
        data = _message(email, self.sender).as_bytes()
        await asyncio.to_thread((self.folder / f"{uuid.uuid4()}.eml").write_bytes, data)


@dataclass(frozen=True, slots=True)
class SmtpMailer:
    host: str
    port: int
    user: str
    password: SecretStr = field(repr=False)
    sender: str

    async def send(self, email: Email) -> None:
        message = _message(email, self.sender)
        await asyncio.to_thread(self._send, message)

    def _send(self, message: EmailMessage) -> None:
        context = ssl.create_default_context()  # checks the certificate and the host name
        if self.port == TLS_PORT:
            with smtplib.SMTP_SSL(
                self.host, self.port, timeout=_TIMEOUT_SECONDS, context=context
            ) as server:
                self._deliver(server, message)
            return
        with smtplib.SMTP(self.host, self.port, timeout=_TIMEOUT_SECONDS) as server:
            server.starttls(context=context)
            self._deliver(server, message)

    def _deliver(self, server: smtplib.SMTP, message: EmailMessage) -> None:
        server.login(self.user, self.password.get_secret_value())
        server.send_message(message)


def open_mailer(settings: Settings) -> Mailer:
    if settings.email_backend == "smtp":
        return _configured_smtp(settings)
    if settings.app_env == "production":
        msg = "production needs EMAIL_BACKEND=smtp"
        raise ConfigurationError(msg)
    if settings.email_backend == "console":
        return ConsoleMailer()
    if settings.email_dir is None or not settings.email_dir.is_dir():
        msg = "EMAIL_DIR must name an existing folder for the emails"
        raise ConfigurationError(msg)
    return FileMailer(settings.email_dir, settings.smtp_from or _DEVELOPMENT_SENDER)


def _configured_smtp(settings: Settings) -> SmtpMailer:
    host, user, password = settings.smtp_host, settings.smtp_user, settings.smtp_password
    if not host or not user or password is None:
        msg = "EMAIL_BACKEND=smtp needs SMTP_HOST, SMTP_USER and SMTP_PASSWORD"
        raise ConfigurationError(msg)
    sender = settings.smtp_from or ""
    if "@" not in parseaddr(sender)[1]:
        msg = "SMTP_FROM must hold an address, such as Dual Lens <no-reply@example.org>"
        raise ConfigurationError(msg)
    return SmtpMailer(host, settings.smtp_port, user, password, sender)
