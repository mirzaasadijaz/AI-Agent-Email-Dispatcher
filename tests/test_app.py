"""The real Streamlit app, driven through its own widgets. SMTP and Gemini are replaced."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

import nodes
from dispatcher.recipients import parse_text
from tests.conftest import FakeTransport
from ui import state

APP = str(Path(__file__).parent.parent / "app.py")


@pytest.fixture
def transport(monkeypatch):
    fake = FakeTransport()
    monkeypatch.setattr(state, "make_transport", lambda: fake)
    return fake


def open_app():
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception
    return app


def click(app, label):
    button = next(b for b in app.button if label in (b.label, b.key))
    assert not button.disabled, f"{label} is disabled"
    button.click().run()
    assert not app.exception, app.exception
    return app


def labels(app):
    return [b.label for b in app.button]


def ready_app(live=False):
    app = open_app()
    app.session_state["values"].update(
        smtp_email="sender@example.com", smtp_password="pw-for-tests", sender_name="Asad", dry_run=not live,
        delay_seconds=0.0, subject="Hello [Recipient Name]", body="Hi [Recipient Name], welcome.",
    )
    app.session_state["recipients"] = parse_text("Ada <ada@example.com>\nBob <bob@example.com>").recipients
    return click(app, "open_preview")


def approve(app):
    box = next(c for c in app.checkbox if c.label.startswith("I reviewed"))
    box.check().run()
    return click(app, "Approve this email")


def finish(app):
    app.session_state["run"].join(10)
    app.run()
    assert not app.exception
    return app


def test_every_page_opens():
    for key, title in [
        ("configuration", "Configuration"), ("recipients", "Recipients"), ("content", "Email content"),
        ("theme", "Theme and styling"), ("attachments", "Attachments"), ("preview", "Preview and approval"),
        ("report", "Sending report"),
    ]:
        assert click(open_app(), f"open_{key}").title[0].value == title


def test_values_survive_page_changes():
    app = click(open_app(), "open_configuration")
    app.text_input(key="w_sender_name").input("Asad Ijaz").run()
    click(app, "next_recipients")
    click(app, "next_content")
    assert "sender_name" in app.session_state["values"]
    assert app.session_state["values"]["sender_name"] == "Asad Ijaz"


def test_manual_recipients_report_problems():
    app = click(open_app(), "open_recipients")
    area = next(t for t in app.text_area if t.label == "Type Recipients Manually")
    area.input("Ada <ada@example.com>\nAda ada@example.com\nbroken")
    click(app, "Add recipients")
    metrics = {m.label: m.value for m in app.metric}
    assert metrics == {"In the list": "1", "Ready to email": "1", "Invalid": "1", "Duplicates removed": "1"}


def test_dry_run_from_preview_to_report(transport):
    app = approve(ready_app())
    click(app, "send")
    finish(app)
    assert transport.connects == 0 and transport.sent == []
    assert app.title[0].value == "Sending report"
    assert {m.label: m.value for m in app.metric}["Simulated (dry run)"] == "2"


def test_live_send_happens_once_despite_reruns(transport):
    app = ready_app(live=True)
    assert "send" not in [b.key for b in app.button]
    approve(app)
    assert transport.sent == []
    click(app, "send")
    finish(app)
    for _ in range(3):
        app.run()
    assert [address for address, _ in transport.sent] == ["ada@example.com", "bob@example.com"]
    assert app.session_state["approval"] is None


def test_an_edit_withdraws_approval_even_if_undone(transport):
    app = approve(ready_app(live=True))
    original = app.text_input(key="w_subject").value
    app.text_input(key="w_subject").input("Changed").run()
    assert app.session_state["approval"] is None
    assert any("approval was withdrawn" in w.value for w in app.warning)
    app.text_input(key="w_subject").input(original).run()
    assert app.session_state["approval"] is None
    assert "send" not in [b.key for b in app.button]
    assert transport.attempts == []


def test_problems_hide_the_approval_section():
    app = ready_app()
    app.text_input(key="w_subject").input("").run()
    assert any("Add an email subject" in e.value for e in app.error)
    assert "Approve this email" not in labels(app)


def test_live_test_email_needs_its_own_confirmation(transport):
    app = ready_app(live=True)
    assert next(b for b in app.button if b.label == "Send Test Email").disabled
    next(c for c in app.checkbox if c.label.startswith("Yes, send one real")).check().run()
    click(app, "Send Test Email")
    assert [address for address, _ in transport.sent] == ["sender@example.com"]
    app.run()
    assert len(transport.sent) == 1


def test_ai_draft_fills_the_editor(monkeypatch):
    answer = json.dumps({"subject": "New subject", "body": "Hi [Recipient Name], AI text."})
    fake = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_: SimpleNamespace(text=answer)))
    monkeypatch.setattr(nodes.genai, "Client", lambda **_: fake)
    app = click(open_app(), "open_content")
    app.session_state["values"]["gemini_key"] = "test-key"
    app.text_area(key="w_prompt").input("Say hello")
    click(app, "generate")
    assert app.text_input(key="w_subject").value == "New subject"
    assert app.text_area(key="w_body").value == "Hi [Recipient Name], AI text."


def test_ai_without_a_key_explains_what_to_do():
    app = click(open_app(), "open_content")
    app.text_area(key="w_prompt").input("Say hello")
    click(app, "generate")
    assert "Google API Key" in app.error[0].value


def test_environment_secrets_never_reach_the_page(monkeypatch):
    monkeypatch.setenv("SMTP_PASSWORD", "env-secret-password")
    monkeypatch.setenv("GOOGLE_API_KEY", "env-secret-key")
    monkeypatch.setenv("SMTP_EMAIL", "sender@example.com")
    app = click(open_app(), "open_configuration")
    assert "env-secret" not in str(app._tree)
    assert app.text_input(key="w_smtp_password").placeholder == "Using the value from the environment"


def test_forced_dry_run_cannot_be_switched_off(monkeypatch, transport):
    monkeypatch.setenv("FORCE_DRY_RUN", "true")
    app = approve(ready_app(live=True))
    click(app, "send")
    finish(app)
    assert transport.sent == []


def test_access_password(monkeypatch):
    monkeypatch.setenv("APP_ACCESS_PASSWORD", "let-me-in")
    app = open_app()
    assert "open_preview" not in [b.key for b in app.button]
    app.text_input[0].input("wrong")
    click(app, "Sign in")
    assert app.error
    app.text_input[0].input("let-me-in")
    click(app, "Sign in")
    assert app.title[0].value == "Dashboard"


def test_custom_theme_validation_message():
    app = click(open_app(), "open_theme")
    app.selectbox(key="w_template_choice").select(state.CUSTOM_CHOICE).run()
    app.text_area(key="w_custom_html").input("<p>nothing</p>").run()
    assert any("{{content}}" in e.value for e in app.error)
    app.text_area(key="w_custom_html").input("<p>{{content}}</p>").run()
    assert any("valid" in s.value for s in app.success)
