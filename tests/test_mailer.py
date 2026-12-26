"""SMTP behaviour against a scripted stand-in for smtplib."""
import smtplib
import ssl

import pytest

from dispatcher.campaign import Plan
from dispatcher.mailer import Failure, SendError, SmtpConfig, SmtpTransport, classify_reply, test_connection
from tests.conftest import make_draft

CONFIG = SmtpConfig("smtp.example.com", 587, "sender@example.com", "app-pass-word")


class FakeSMTP:
    script = {}
    log = []

    def __init__(self, host, port, timeout=None, **kwargs):
        self._do("connect", (host, port, timeout))

    def _do(self, step, detail=None, default=(250, b"ok")):
        FakeSMTP.log.append((step, detail))
        result = FakeSMTP.script.get(step, default)
        if isinstance(result, Exception):
            raise result
        return result

    def ehlo(self): return self._do("ehlo")
    def starttls(self, context=None): return self._do("starttls", context)
    def login(self, user, password): return self._do("login", user)
    def noop(self): return self._do("noop")
    def rset(self): return self._do("rset")
    def has_extn(self, name): return False
    def mail(self, sender, options=()): return self._do("mail", sender)
    def rcpt(self, recipient): return self._do("rcpt", recipient)
    def data(self, payload): return self._do("data", payload)
    def quit(self): return self._do("quit")
    def close(self): FakeSMTP.log.append(("close", None))


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.script, FakeSMTP.log = {}, []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)


def steps():
    return [step for step, _ in FakeSMTP.log]


def send(**script):
    transport = SmtpTransport(CONFIG)
    transport.connect()
    FakeSMTP.script = script
    plan = Plan(make_draft())
    message = plan.build_message(plan.render(plan.recipients[0]))
    transport.send(message, "sender@example.com", "person0@example.com")


def failure(call, *args, **kwargs):
    with pytest.raises(SendError) as caught:
        call(*args, **kwargs)
    return caught.value


def test_login_happens_only_after_verified_tls():
    test_connection(CONFIG)
    assert steps() == ["connect", "ehlo", "starttls", "ehlo", "login", "quit"]
    context = dict(FakeSMTP.log)["starttls"]
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert FakeSMTP.log[0][1] == ("smtp.example.com", 587, 30)


def test_no_tls_means_no_login():
    FakeSMTP.script = {"starttls": smtplib.SMTPNotSupportedError("no STARTTLS")}
    assert failure(test_connection, CONFIG).kind is Failure.SETUP
    assert "login" not in steps()


def test_wrong_password_is_a_setup_problem_and_not_leaked():
    FakeSMTP.script = {"login": smtplib.SMTPAuthenticationError(535, b"bad app-pass-word")}
    problem = failure(test_connection, CONFIG)
    assert problem.kind is Failure.SETUP
    assert "app-pass-word" not in problem.reason
    assert "app-pass-word" not in repr(CONFIG)


def test_missing_credentials_never_connect():
    assert failure(test_connection, SmtpConfig("smtp.example.com", 587, "", "")).kind is Failure.SETUP
    assert FakeSMTP.log == []


@pytest.mark.parametrize("exc", [TimeoutError("timed out"), ConnectionRefusedError("refused")])
def test_connection_failures_are_transient(exc):
    FakeSMTP.script = {"connect": exc}
    assert failure(test_connection, CONFIG).kind is Failure.TRANSIENT


@pytest.mark.parametrize("script, kind", [
    ({"rcpt": (550, b"5.1.1 no such user")}, Failure.PERMANENT),
    ({"rcpt": (451, b"4.3.0 try later")}, Failure.TRANSIENT),
    ({"rcpt": (452, b"4.2.2 mailbox over quota exceeded")}, Failure.TRANSIENT),
    ({"mail": (550, b"5.4.5 Daily user sending limit exceeded")}, Failure.QUOTA),
    ({"rcpt": smtplib.SMTPServerDisconnected("gone")}, Failure.TRANSIENT),
    ({"data": smtplib.SMTPDataError(554, b"5.7.1 spam")}, Failure.PERMANENT),
    ({"data": (554, b"5.7.1 spam")}, Failure.PERMANENT),
    ({"data": smtplib.SMTPServerDisconnected("gone")}, Failure.AMBIGUOUS),
    ({"data": TimeoutError("timed out")}, Failure.AMBIGUOUS),
])
def test_failures_are_sorted_by_what_is_safe(script, kind):
    assert failure(send, **script).kind is kind


def test_accepted_message_uses_crlf():
    send()
    payload = dict(FakeSMTP.log)["data"]
    assert b"\r\n" in payload and b"\n" not in payload.replace(b"\r\n", b"")


def test_a_dead_idle_connection_is_replaced():
    transport = SmtpTransport(CONFIG)
    transport.connect()
    FakeSMTP.script = {"noop": smtplib.SMTPServerDisconnected("idle")}
    transport.connect()
    assert steps().count("connect") == 2


def test_too_many_logins_is_a_quota_signal():
    assert classify_reply(454, b"4.7.0 Too many login attempts, please try again later.").kind is Failure.QUOTA
