"""The real SMTP client against a local TLS server. Nothing leaves this machine."""
import socket
import ssl

import pytest
import trustme
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult

from dispatcher.mailer import Failure, SendError, SmtpConfig, SmtpTransport, test_connection
from dispatcher.runner import ACCEPTED, FAILED
from tests.conftest import make_draft, run_campaign


class Inbox:
    def __init__(self):
        self.messages = []

    async def handle_RCPT(self, server, session, envelope, address, options):
        if address == "person1@example.com":
            return "550 5.1.1 No such user"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        assert session.ssl is not None
        self.messages.append((envelope.rcpt_tos[0], envelope.content))
        return "250 Accepted"


@pytest.fixture
def authority():
    return trustme.CA()


@pytest.fixture
def server(authority):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    authority.issue_cert("localhost").configure_cert(context)
    inbox = Inbox()

    def authenticate(server, session, envelope, mechanism, data):
        return AuthResult(success=data.password == b"secret-pass", handled=False)

    controller = Controller(
        inbox, hostname="127.0.0.1", port=0, tls_context=context, require_starttls=True,
        auth_required=True, authenticator=authenticate,
    )
    # Controller connects to its own port on start, so pick a free one first.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        controller.port = probe.getsockname()[1]
    controller.start()
    yield controller, inbox
    controller.stop()


def config(controller, password="secret-pass"):
    return SmtpConfig("localhost", controller.port, "sender@example.com", password, timeout=5)


def test_full_campaign_over_starttls(server, authority, store, monkeypatch, tmp_path):
    controller, inbox = server
    bundle = tmp_path / "ca.pem"
    authority.cert_pem.write_to_path(str(bundle))
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    transport = SmtpTransport(config(controller))
    snapshot = run_campaign(store, transport, make_draft())
    assert [r.status for r in snapshot.records] == [ACCEPTED, FAILED, ACCEPTED]
    assert [address for address, _ in inbox.messages] == ["person0@example.com", "person2@example.com"]
    assert b"Subject: Hello Person 0" in inbox.messages[0][1]

    with pytest.raises(SendError) as wrong:
        test_connection(config(controller, "wrong"))
    assert wrong.value.kind is Failure.SETUP


def test_untrusted_certificate_is_refused(server):
    controller, inbox = server
    with pytest.raises(SendError) as refused:
        test_connection(config(controller))
    assert refused.value.kind is Failure.SETUP and "verified" in refused.value.reason
    assert inbox.messages == []
