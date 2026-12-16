"""Sending notification emails over an encrypted connection (SRS 6.2, 6.3, SEC-05)."""

import asyncio
import logging
import smtplib
import ssl
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path
from typing import Any, ClassVar, Self

import pytest
from pydantic import SecretStr

from app.config import ConfigurationError
from app.notifications.mail import (
    ConsoleMailer,
    Email,
    FileMailer,
    SmtpMailer,
    UnsendableError,
    open_mailer,
)
from app.notifications.outbox import LEASE
from app.notifications.templates import TEMPLATES, render
from tests.support.api import LIVE, settings

ADDRESS = "asha@student.example"
PASSWORD = "not-a-real-password"  # noqa: S105 - looked for in output
EMAIL = Email(to=ADDRESS, subject="Résultats", text="Bonjour\n")
SMTP: dict[str, Any] = {
    "email_backend": "smtp",
    "smtp_host": "mail.example",
    "smtp_user": "login",
    "smtp_password": SecretStr(PASSWORD),
    "smtp_from": "Dual Lens <no-reply@duallens.example>",
}


class FakeServer:
    """Records what happens in which order, like a mail server would see it."""

    log: ClassVar[list[str]] = []
    sent: ClassVar[list[EmailMessage]] = []
    refuses_tls: ClassVar[bool] = False

    def __init__(self, host: str, port: int, **options: Any) -> None:
        assert options["timeout"] * 12 < LEASE.total_seconds()  # every step of one email
        self.log.append(f"{type(self).__name__} {host}:{port}")
        if "context" in options:
            _check(options["context"])

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.log.append("quit")

    def starttls(self, *, context: ssl.SSLContext) -> None:
        _check(context)
        if self.refuses_tls:
            raise smtplib.SMTPNotSupportedError
        self.log.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.log.append(f"login {user} {password == PASSWORD}")

    def send_message(self, message: EmailMessage) -> None:
        self.log.append("send")
        self.sent.append(message)


class FakeTlsServer(FakeServer):
    pass


def _check(context: ssl.SSLContext) -> None:
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname


@pytest.fixture(autouse=True)
def server(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeServer.log.clear()
    FakeServer.sent.clear()
    monkeypatch.setattr(smtplib, "SMTP", FakeServer)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeTlsServer)


async def test_the_password_is_sent_only_after_the_connection_is_encrypted() -> None:
    await open_mailer(settings(**SMTP)).send(EMAIL)
    assert FakeServer.log == [
        "FakeServer mail.example:587",
        "starttls",
        "login login True",
        "send",
        "quit",
    ]
    (message,) = FakeServer.sent
    assert message["To"] == ADDRESS
    assert message["From"] == "Dual Lens <no-reply@duallens.example>"
    assert message["Subject"] == "Résultats"
    assert message.get_content() == "Bonjour\n"
    assert message["Auto-Submitted"] == "auto-generated"  # no out-of-office replies


async def test_port_465_is_encrypted_from_the_start() -> None:
    await open_mailer(settings(**SMTP, smtp_port=465)).send(EMAIL)
    assert FakeServer.log[:2] == ["FakeTlsServer mail.example:465", "login login True"]


async def test_nothing_is_sent_without_encryption(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FakeServer, "refuses_tls", True)
    with pytest.raises(smtplib.SMTPException):
        await open_mailer(settings(**SMTP)).send(EMAIL)
    assert "login login True" not in FakeServer.log
    assert FakeServer.sent == []


@pytest.mark.parametrize(
    "values",
    [
        {"to": f"{ADDRESS}\nBcc: everyone@example.test"},
        {"subject": "s\nBcc: everyone@example.test"},
        {"to": f"{ADDRESS}, everyone@example.test"},
        {"to": f"Everyone <{ADDRESS}>"},
        {"to": "no address"},
        {"to": ""},
    ],
)
async def test_an_email_goes_to_exactly_one_address(values: dict[str, str]) -> None:
    email = Email(**({"to": ADDRESS, "subject": "s", "text": "t"} | values))
    with pytest.raises(UnsendableError):
        await open_mailer(settings(**SMTP)).send(email)
    assert FakeServer.sent == []


def test_a_file_holds_the_whole_message(tmp_path: Path) -> None:
    asyncio.run(FileMailer(tmp_path, "Dual Lens <a@b.example>").send(EMAIL))
    (file,) = tmp_path.glob("*.eml")
    message = message_from_bytes(file.read_bytes(), policy=policy.default)
    assert (message["To"], message["Subject"]) == (ADDRESS, "Résultats")


async def test_the_console_shows_the_message(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="dual_lens.mail"):
        await ConsoleMailer().send(EMAIL)
    assert ADDRESS in caplog.text
    assert "Bonjour" in caplog.text


def test_the_settings_decide_how_email_is_sent(tmp_path: Path) -> None:
    assert isinstance(open_mailer(settings()), ConsoleMailer)
    assert isinstance(open_mailer(settings(email_backend="file", email_dir=tmp_path)), FileMailer)
    mailer = open_mailer(settings(**SMTP))
    assert isinstance(mailer, SmtpMailer)
    assert PASSWORD not in repr(mailer)
    assert ADDRESS not in repr(EMAIL)


@pytest.mark.parametrize(
    ("values", "name"),
    [
        ({**LIVE, "app_env": "production"}, "EMAIL_BACKEND"),  # the console would show addresses
        ({"email_backend": "file"}, "EMAIL_DIR"),
        ({"email_backend": "file", "email_dir": Path("no such folder")}, "EMAIL_DIR"),
        ({**SMTP, "smtp_host": None}, "SMTP_HOST"),
        ({**SMTP, "smtp_from": None}, "SMTP_FROM"),
        ({**SMTP, "smtp_from": "no address"}, "SMTP_FROM"),
        ({**SMTP, "smtp_password": None}, "SMTP_PASSWORD"),
    ],
)
def test_a_wrong_mail_setting_stops_the_start(values: dict[str, Any], name: str) -> None:
    with pytest.raises(ConfigurationError, match=name):
        open_mailer(settings(**values))


# ---------------------------------------------------------------- what the emails say
@pytest.mark.parametrize("template", sorted(TEMPLATES))
def test_every_email_names_the_hackathon_and_links_to_our_page(template: str) -> None:
    subject, body = render(template, {"hackathon": "Smart Campus"}, site="https://duallens.example")
    assert "Smart Campus" in subject
    assert "https://duallens.example" in body
    assert "score" not in body.casefold()  # a score is shown only after signing in


def test_a_name_with_line_breaks_stays_on_one_line() -> None:
    subject, _ = render("results_released", {"hackathon": "A\r\nBcc: x@y.z"}, site="https://x.test")
    assert "\n" not in subject
    assert "\r" not in subject


def test_an_unknown_template_or_a_missing_value_is_refused() -> None:
    for template in ("nothing", "results_released"):
        with pytest.raises(UnsendableError):
            render(template, {}, site="https://x.test")
