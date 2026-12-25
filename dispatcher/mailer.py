"""SMTP over verified TLS, with errors sorted by what is safe to do next."""
from __future__ import annotations

import re
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from enum import Enum
from typing import Optional, Protocol

from dispatcher.config import SECURITY_SSL, SECURITY_STARTTLS
from dispatcher.redaction import redact_secrets


class Failure(Enum):
    TRANSIENT = "transient"  # refused for now, certainly not sent, safe to retry
    PERMANENT = "permanent"  # refused for good, do not retry
    QUOTA = "quota"  # the provider asked us to stop
    SETUP = "setup"  # login, TLS or address problem, nobody can be emailed
    AMBIGUOUS = "ambiguous"  # connection lost after the message was handed over


class SendError(Exception):
    def __init__(self, kind: Failure, reason: str) -> None:
        super().__init__(reason)
        self.kind = kind
        self.reason = reason


@dataclass(frozen=True)
class SmtpConfig:
    server: str
    port: int
    email: str
    password: str = field(repr=False)
    security: str = SECURITY_STARTTLS
    timeout: int = 30


class Transport(Protocol):
    def connect(self) -> None: ...
    def send(self, message: EmailMessage, sender: str, recipient: str) -> None: ...
    def close(self) -> None: ...


_MAILBOX_FULL = re.compile(r"\b[45]\.2\.[12]\b")
_QUOTA = re.compile(
    r"\b5\.4\.5\b|\b4\.7\.28\b|sending (limit|quota)|(daily|hourly).{0,40}(limit|quota)|rate.?limit|throttl"
    r"|too many (messages|emails|login|connections)|quota exceeded|limit exceeded",
    re.IGNORECASE,
)


def _text(code: int, message: object) -> str:
    detail = message.decode("utf-8", "replace") if isinstance(message, bytes) else str(message)
    return f"{code} {' '.join(detail.split())}"[:300]


def classify_reply(code: int, message: object) -> SendError:
    text = _text(code, message)
    if _QUOTA.search(text) and not _MAILBOX_FULL.search(text):
        return SendError(Failure.QUOTA, f"The provider's sending limit was reached: {text}")
    if code in (530, 534, 535, 538):
        return SendError(Failure.SETUP, f"The server requires a valid login: {text}")
    if 400 <= code < 500:
        return SendError(Failure.TRANSIENT, f"Temporarily refused: {text}")
    return SendError(Failure.PERMANENT, f"Refused: {text}")


class SmtpTransport:
    def __init__(self, config: SmtpConfig) -> None:
        self.config = config
        self._server: Optional[smtplib.SMTP] = None

    def _error(self, kind: Failure, reason: str) -> SendError:
        return SendError(kind, redact_secrets(reason, [self.config.password]))

    def connect(self) -> None:
        if self._server is not None:
            try:
                if self._server.noop()[0] == 250:
                    return
            except (smtplib.SMTPException, OSError):
                pass
            self.close()
        c = self.config
        if not c.server or not c.email or not c.password:
            raise self._error(Failure.SETUP, "Add the SMTP server, sender email and app password.")
        context = ssl.create_default_context()
        server = None
        try:
            if c.security == SECURITY_SSL:
                server = smtplib.SMTP_SSL(c.server, c.port, timeout=c.timeout, context=context)
                server.ehlo()
            else:
                server = smtplib.SMTP(c.server, c.port, timeout=c.timeout)
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
            server.login(c.email, c.password)
        except Exception as exc:
            if server is not None:
                server.close()
            raise self._connect_error(exc) from None
        self._server = server

    def _connect_error(self, exc: Exception) -> SendError:
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            reply = classify_reply(exc.smtp_code, exc.smtp_error)
            if reply.kind in (Failure.QUOTA, Failure.TRANSIENT):
                return self._error(reply.kind, reply.reason)
            return self._error(
                Failure.SETUP, "Sign-in was refused. Check the email and app password. "
                + _text(exc.smtp_code, exc.smtp_error))
        if isinstance(exc, smtplib.SMTPNotSupportedError):
            return self._error(Failure.SETUP, "The server does not offer the required TLS or login method.")
        if isinstance(exc, ssl.SSLError):
            return self._error(Failure.SETUP, f"A secure connection could not be verified: {exc.reason or exc}")
        if isinstance(exc, smtplib.SMTPResponseException):
            reply = classify_reply(exc.smtp_code, exc.smtp_error)
            return self._error(reply.kind, reply.reason)
        if isinstance(exc, (smtplib.SMTPException, OSError)):
            return self._error(Failure.TRANSIENT, f"Could not connect to the server: {exc}")
        return self._error(Failure.SETUP, f"The connection failed: {type(exc).__name__}")

    def send(self, message: EmailMessage, sender: str, recipient: str) -> None:
        """Send one message. Returns only when the server has accepted it.

        The SMTP steps run separately because it matters where a failure happens. Before DATA,
        nothing was sent. During DATA, a lost connection leaves the outcome unknown.
        """
        if self._server is None:
            raise self._error(Failure.TRANSIENT, "Not connected.")
        server = self._server
        payload = message.as_bytes()
        options = [f"size={len(payload)}"] if server.has_extn("size") else []
        try:
            code, reply = server.mail(sender, options)
            if code != 250:
                raise classify_reply(code, reply)
            code, reply = server.rcpt(recipient)
            if code not in (250, 251):
                raise classify_reply(code, reply)
        except SendError as exc:
            self._reset()
            raise self._error(exc.kind, exc.reason) from None
        except (smtplib.SMTPException, OSError) as exc:
            self.close()
            raise self._error(Failure.TRANSIENT, f"The connection dropped before sending: {exc}") from None
        try:
            code, reply = server.data(payload)
        except smtplib.SMTPDataError as exc:
            self._reset()
            refused = classify_reply(exc.smtp_code, exc.smtp_error)
            raise self._error(refused.kind, refused.reason) from None
        except (smtplib.SMTPException, OSError) as exc:
            self.close()
            raise self._error(
                Failure.AMBIGUOUS,
                f"The connection was lost while sending, so the email may or may not have gone out: {exc}",
            ) from None
        if code != 250:
            self._reset()
            refused = classify_reply(code, reply)
            raise self._error(refused.kind, refused.reason)

    def _reset(self) -> None:
        try:
            if self._server is not None:
                self._server.rset()
        except (smtplib.SMTPException, OSError):
            self.close()

    def close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.quit()
            except (smtplib.SMTPException, OSError):
                server.close()


class DryRunTransport:
    """Builds the full message and stops there. It has no way to open a connection."""

    def connect(self) -> None:
        return None

    def send(self, message: EmailMessage, sender: str, recipient: str) -> None:
        message.as_bytes()

    def close(self) -> None:
        return None


def test_connection(config: SmtpConfig) -> None:
    """Connect, secure and sign in, then hang up. No email is sent."""
    transport = SmtpTransport(config)
    transport.connect()
    transport.close()


test_connection.__test__ = False  # not a pytest test
