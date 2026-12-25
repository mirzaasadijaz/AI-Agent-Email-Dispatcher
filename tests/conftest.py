import io
import socket

import pytest
from PIL import Image

from dispatcher.campaign import Draft, Plan, SendPolicy, approve
from dispatcher.mailer import SendError
from dispatcher.recipients import Recipient
from dispatcher.runner import CampaignRun
from dispatcher.storage import Store


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    """Any attempt to leave this machine fails the test."""
    real_connect = socket.socket.connect

    def guarded(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1"):
            raise AssertionError(f"Test tried to reach {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch, tmp_path):
    for name in ("GOOGLE_API_KEY", "SMTP_EMAIL", "SMTP_PASSWORD", "SMTP_SERVER", "SMTP_PORT", "SMTP_SECURITY",
                 "DRY_RUN", "FORCE_DRY_RUN", "MAX_EMAILS_PER_RUN", "MAX_EMAILS_PER_DAY", "SEND_DELAY_SECONDS",
                 "MAX_RETRIES", "APP_ACCESS_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DISPATCHER_DATA_DIR", str(tmp_path / "app-data"))


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "store")


def image_bytes(kind="PNG", size=(40, 30)):
    output = io.BytesIO()
    Image.new("RGB", size, "navy").save(output, kind)
    return output.getvalue()


def people(count=3):
    return [Recipient(email=f"person{i}@example.com", name=f"Person {i}") for i in range(count)]


def make_draft(**changes):
    policy = SendPolicy(**{"dry_run": False, "delay_seconds": 0, **changes.pop("policy", {})})
    values = {
        "subject": "Hello [Recipient Name]", "body": "Hi [Recipient Name],\n\nRegards,\n[Your Name]",
        "recipients": people(), "sender_email": "sender@example.com", "sender_name": "Asad Ijaz",
        "smtp_server": "smtp.example.com", "policy": policy,
    }
    return Draft(**{**values, **changes})


class FakeTransport:
    """Records messages. ``failures`` maps an address to a list of errors raised in order."""

    def __init__(self, failures=None, connect_errors=()):
        self.failures = {k: list(v) for k, v in (failures or {}).items()}
        self.connect_errors = list(connect_errors)
        self.sent, self.attempts, self.connects, self.closed = [], [], 0, False

    def connect(self):
        self.connects += 1
        if self.connect_errors:
            raise self.connect_errors.pop(0)

    def send(self, message, sender, recipient):
        self.attempts.append(recipient)
        if self.failures.get(recipient):
            raise self.failures[recipient].pop(0)
        self.sent.append((recipient, message))

    def close(self):
        self.closed = True


def run_campaign(store, transport, draft=None, wait=lambda seconds: False, before=None):
    plan = Plan(draft or make_draft(), store.suppressed_keys())
    run = CampaignRun(plan, approve(plan, True), store, lambda: transport, wait=wait)
    if before:
        before(run)
    run.run()
    return run.snapshot()


def error(kind, reason="test failure"):
    return SendError(kind, reason)
