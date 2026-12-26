from email import message_from_bytes
from email.policy import default

import pytest

from dispatcher.attachments import validate_attachment
from dispatcher.campaign import ApprovalError, Plan, approve
from dispatcher.recipients import Recipient
from dispatcher.runner import CampaignRun
from dispatcher.signature import DEMO_SIGNATURE, Signature, prepare_photo
from tests.conftest import FakeTransport, image_bytes, make_draft, people


def parsed(plan, index=0):
    message = plan.build_message(plan.render(plan.recipients[index]))
    return message_from_bytes(message.as_bytes(), policy=default)


def test_message_is_personalised_in_every_part():
    message = parsed(Plan(make_draft()), 1)
    assert message["Subject"] == "Hello Person 1"
    assert message["To"] == "Person 1 <person1@example.com>"
    assert message["From"] == "Asad Ijaz <sender@example.com>"
    for kind in ("plain", "html"):
        assert "Hi Person 1," in message.get_body((kind,)).get_content()
    assert message["Message-ID"].endswith("@example.com>") and message["Date"]


def test_names_are_escaped_in_html():
    draft = make_draft(recipients=[Recipient("x@example.com", "<script>x</script> & *Co*")])
    email = Plan(draft).render(draft.recipients[0])
    assert "<script>" not in email.html
    assert "&amp; *Co*" in email.html


@pytest.mark.parametrize("subject", ["Hi\nBcc: victim@example.com", "Hi\r\nX: y"])
def test_header_injection_through_the_subject_is_blocked(subject):
    assert "The subject must be a single line." in Plan(make_draft(subject=subject)).errors


def test_header_injection_through_names_is_neutralised():
    draft = make_draft(
        recipients=[Recipient("x@example.com", "X")], sender_name="A\r\nBcc: v@example.com",
    )
    message = parsed(Plan(draft))
    assert message["Bcc"] is None
    evil = make_draft(recipients=[Recipient("x@example.com", "X\nBcc: v@example.com")])
    with pytest.raises(ValueError):
        parsed(Plan(evil))


def test_attachments_and_inline_images():
    photo = prepare_photo(image_bytes())
    draft = make_draft(
        attachments=[
            validate_attachment("chart.png", image_bytes(), inline=True),
            validate_attachment("terms.pdf", b"%PDF-1.7"),
        ],
        signature=Signature(full_name="Asad", photo_b64=photo),
    )
    plan = Plan(draft)
    message = parsed(plan)
    assert [p.get_filename() for p in message.iter_attachments()] == ["terms.pdf"]
    ids = {p["Content-ID"] for p in message.walk() if p["Content-ID"]}
    assert ids == {f"<{draft.attachments[0].content_id}>", "<signature-photo>"}
    preview = plan.preview_html(plan.render(plan.recipients[0]))
    assert "cid:" not in preview and preview.count("data:image/") == 2


def test_unsubscribe_contact_is_added():
    message = parsed(Plan(make_draft(unsubscribe_email="stop@example.com")))
    assert message["List-Unsubscribe"] == "<mailto:stop@example.com?subject=unsubscribe>"
    assert "stop@example.com" in message.get_body(("plain",)).get_content()


@pytest.mark.parametrize("changes, expected", [
    ({"recipients": []}, "at least one recipient"),
    ({"subject": " "}, "subject"),
    ({"body": ""}, "body"),
    ({"sender_email": ""}, "sender email"),
    ({"sender_email": "nope"}, "not valid"),
    ({"template": "<p>x</p>"}, "{{content}}"),
    ({"body": "[Recipient City]"}, "no value for 3"),
])
def test_problems_block_approval(changes, expected):
    plan = Plan(make_draft(**changes))
    assert any(expected in e for e in plan.errors)
    with pytest.raises(ApprovalError):
        approve(plan, True)


def test_approval_needs_explicit_confirmation():
    with pytest.raises(ApprovalError, match="Confirm"):
        approve(Plan(make_draft()), False)


@pytest.mark.parametrize("change", [
    {"subject": "Other"}, {"body": "Other"}, {"template": "<b>{{content}}</b>"}, {"sender_name": "Other"},
    {"sender_email": "other@example.com"}, {"signature": DEMO_SIGNATURE}, {"smtp_server": "other.example.com"},
    {"recipients": people(2)}, {"policy": {"dry_run": True}}, {"policy": {"max_per_run": 1}},
    {"attachments": [validate_attachment("a.txt", b"x")]}, {"unsubscribe_email": "s@example.com"},
])
def test_any_change_invalidates_the_approval(change, store):
    approval = approve(Plan(make_draft()), True)
    assert approval.matches(Plan(make_draft()))
    changed = Plan(make_draft(**change))
    assert not approval.matches(changed)
    with pytest.raises(ApprovalError, match="changed"):
        CampaignRun(changed, approval, store, FakeTransport)


def test_new_suppression_invalidates_the_approval():
    approval = approve(Plan(make_draft()), True)
    assert not approval.matches(Plan(make_draft(), {"person0@example.com"}))


def test_approval_works_once(store):
    plan = Plan(make_draft())
    approval = approve(plan, True)
    CampaignRun(plan, approval, store, FakeTransport)
    with pytest.raises(ApprovalError, match="already used"):
        CampaignRun(plan, approval, store, FakeTransport)


def test_editing_the_draft_does_not_change_an_existing_plan():
    draft = make_draft()
    plan = Plan(draft)
    draft.recipients[0].name = "Changed"
    draft.body = "Changed"
    assert "Hi Person 0" in plan.render(plan.recipients[0]).text
