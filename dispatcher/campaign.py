"""Freeze a draft into a plan, render it per recipient, and guard it with an approval."""
from __future__ import annotations

import base64
import copy
import hashlib
import html
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, make_msgid
from typing import Dict, List, Optional, Set

from dispatcher.attachments import Attachment, check_total
from dispatcher.personalization import (
    fill_recipient,
    fill_sender,
    missing_fields,
    unknown_placeholders,
)
from dispatcher.recipients import Recipient, clean_text, normalize_email
from dispatcher.signature import PHOTO_CID, Signature, render_html, render_text
from dispatcher.templates import (
    GMAIL_CLIP_BYTES,
    SIMPLE_TEMPLATE,
    TemplateRenderer,
    body_to_html,
    plain_text,
    validate_template,
)

MAX_SUBJECT = 250
_POLICY = SMTP.clone(cte_type="7bit")


@dataclass
class SendPolicy:
    dry_run: bool = True
    max_per_run: int = 50
    max_per_day: int = 200
    delay_seconds: float = 2.0
    max_retries: int = 2
    allow_resend: bool = False


@dataclass
class Draft:
    subject: str
    body: str
    recipients: List[Recipient]
    sender_email: str
    sender_name: str = ""
    sender_title: str = ""
    sender_company: str = ""
    template: str = SIMPLE_TEMPLATE
    signature: Optional[Signature] = None
    attachments: List[Attachment] = field(default_factory=list)
    unsubscribe_email: str = ""
    smtp_server: str = ""
    smtp_port: int = 587
    smtp_security: str = "STARTTLS"
    policy: SendPolicy = field(default_factory=SendPolicy)


@dataclass(frozen=True)
class RenderedEmail:
    recipient: Recipient
    subject: str
    html: str
    text: str


class Plan:
    """An immutable copy of everything that will be sent.

    The preview and the sender both render from the same plan, so what is approved is what goes out.
    """

    def __init__(self, draft: Draft, suppressed: Set[str] = frozenset()) -> None:
        self._draft = copy.deepcopy(draft)
        d = self._draft
        self.recipients = [r for r in d.recipients if r.key not in suppressed]
        self.suppressed = [r for r in d.recipients if r.key in suppressed]
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self._subject = fill_sender(d.subject, d.sender_name, d.sender_title, d.sender_company).strip()
        self._body = fill_sender(d.body, d.sender_name, d.sender_title, d.sender_company).strip()
        self._body_html = body_to_html(self._body)
        self._body_text = plain_text(self._body)
        self._renderer = TemplateRenderer(d.template)
        self._signature_html, self._signature_text = self._closing()
        self._validate()
        self.fingerprint = self._fingerprint()

    @property
    def policy(self) -> SendPolicy:
        return copy.copy(self._draft.policy)

    @property
    def sender_email(self) -> str:
        return self._draft.sender_email

    @property
    def smtp_target(self) -> tuple:
        return self._draft.smtp_server, self._draft.smtp_port, self._draft.smtp_security

    @property
    def attachments(self) -> List[Attachment]:
        return list(self._draft.attachments)

    @property
    def subject_template(self) -> str:
        return self._subject

    def _closing(self) -> tuple:
        d = self._draft
        markup = render_html(d.signature) if d.signature else ""
        text = render_text(d.signature) if d.signature else ""
        if d.unsubscribe_email:
            address = html.escape(d.unsubscribe_email, quote=True)
            markup += (
                '<p style="margin:24px 0 0 0;font-family:Arial,Helvetica,sans-serif;font-size:12px;'
                'line-height:18px;color:#6b7480;">To stop receiving these emails, write to '
                f'<a href="mailto:{address}?subject=unsubscribe" style="color:#6b7480;">{address}</a>.</p>'
            )
            text += f"\n\nTo stop receiving these emails, write to {d.unsubscribe_email}."
        return markup, text.strip()

    def _validate(self) -> None:
        d = self._draft
        if not d.recipients:
            self.errors.append("Add at least one recipient.")
        elif not self.recipients:
            self.errors.append("Every recipient is on the suppression list.")
        if not self._subject:
            self.errors.append("Add an email subject.")
        elif any(ord(c) < 32 for c in self._subject):
            self.errors.append("The subject must be a single line.")
        elif len(self._subject) > MAX_SUBJECT:
            self.errors.append(f"The subject is longer than {MAX_SUBJECT} characters.")
        if not self._body:
            self.errors.append("Write or generate the email body.")
        for label, address in (("sender", d.sender_email), ("unsubscribe", d.unsubscribe_email)):
            if not address:
                if label == "sender":
                    self.errors.append("Add the sender email in Configuration.")
                continue
            try:
                normalize_email(address)
            except ValueError as exc:
                self.errors.append(f"The {label} email is not valid: {exc}")
        self.errors += validate_template(d.template).errors
        self.errors += check_total(d.attachments)

        gaps: Dict[str, int] = {}
        for recipient in self.recipients:
            for token in missing_fields(f"{self._subject}\n{self._body}", recipient):
                gaps[token] = gaps.get(token, 0) + 1
        for token, count in gaps.items():
            self.errors.append(f"{token} has no value for {count} recipient(s). Add the data or remove it.")
        nameless = sum(1 for r in self.recipients if not r.name)
        if nameless and "recipient name" in f"{self._subject} {self._body}".lower():
            self.warnings.append(f"{nameless} recipient(s) have no name, so [Recipient Name] becomes 'there'.")
        unknown = unknown_placeholders(f"{self._subject}\n{self._body}")
        if unknown:
            self.warnings.append("Sent exactly as written: " + ", ".join(unknown[:5]))

    def _fingerprint(self) -> str:
        d = self._draft
        payload = {
            "subject": d.subject, "body": d.body, "template": d.template,
            "sender": [d.sender_email, d.sender_name, d.sender_title, d.sender_company],
            "signature": d.signature.to_dict() if d.signature else None,
            "unsubscribe": d.unsubscribe_email,
            "recipients": [[r.email, r.name, sorted(r.fields.items())] for r in self.recipients],
            "attachments": [[a.name, a.mime_type, a.inline, a.digest] for a in d.attachments],
            "smtp": [d.smtp_server, d.smtp_port, d.smtp_security],
            "policy": asdict(d.policy),
        }
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode()
        return hashlib.sha256(encoded).hexdigest()

    def render(self, recipient: Recipient, subject_prefix: str = "") -> RenderedEmail:
        subject = clean_text(subject_prefix + fill_recipient(self._subject, recipient), 998)
        content = fill_recipient(self._body_html, recipient, wrap=lambda v: html.escape(v, quote=True))
        for item in self._draft.attachments:
            if item.inline:
                content += (
                    f'<p style="margin:20px 0 0 0;"><img src="cid:{item.content_id}" '
                    f'alt="{html.escape(item.name, quote=True)}" width="520" '
                    'style="display:block;width:100%;max-width:520px;height:auto;"></p>'
                )
        document = self._renderer.render(
            content, subject, self._signature_html, company=self._draft.sender_company
        )
        text = fill_recipient(self._body_text, recipient)
        if self._signature_text:
            text += f"\n\n{self._signature_text}"
        return RenderedEmail(recipient, subject, document, text)

    def size_warnings(self, email: RenderedEmail) -> List[str]:
        if len(email.html.encode()) > GMAIL_CLIP_BYTES:
            return ["The HTML is larger than 102 KB, so Gmail will probably clip it."]
        return []

    def message_key(self, recipient: Recipient) -> str:
        """Identity used to prevent duplicates: same person, same subject, same text."""
        subject = fill_recipient(self._subject, recipient)
        text = fill_recipient(self._body, recipient)
        return "\x1f".join([recipient.key, subject, text])

    def preview_html(self, email: RenderedEmail) -> str:
        """Swap cid: references for data: URLs so inline images show in the browser."""
        document = email.html
        for item in self._draft.attachments:
            if item.inline:
                document = document.replace(f"cid:{item.content_id}", _data_url(item.mime_type, item.data))
        signature = self._draft.signature
        if signature and signature.photo_b64:
            document = document.replace(f"cid:{PHOTO_CID}", f"data:image/jpeg;base64,{signature.photo_b64}")
        return document

    def build_message(self, email: RenderedEmail) -> EmailMessage:
        """Build the MIME message. EmailMessage itself refuses line breaks in headers."""
        d = self._draft
        message = EmailMessage(policy=_POLICY)
        sender = normalize_email(d.sender_email)
        display = clean_text(d.sender_name, 120) or "The Team"
        message["From"] = Address(display_name=display, addr_spec=sender)
        message["To"] = Address(display_name=email.recipient.name, addr_spec=email.recipient.email)
        message["Subject"] = email.subject
        message["Date"] = format_datetime(datetime.now(timezone.utc))
        message["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2])
        if d.unsubscribe_email:
            message["List-Unsubscribe"] = f"<mailto:{normalize_email(d.unsubscribe_email)}?subject=unsubscribe>"
        message.set_content(email.text)
        message.add_alternative(email.html, subtype="html")
        html_part = message.get_payload()[1]
        for item in d.attachments:
            if item.inline and f"cid:{item.content_id}" in email.html:
                main, sub = item.mime_type.split("/")
                html_part.add_related(
                    item.data, main, sub, cid=f"<{item.content_id}>", filename=item.name, disposition="inline"
                )
        if d.signature and d.signature.photo_b64 and f"cid:{PHOTO_CID}" in email.html:
            html_part.add_related(
                d.signature.photo, "image", "jpeg", cid=f"<{PHOTO_CID}>",
                filename="signature-photo.jpg", disposition="inline",
            )
        for item in d.attachments:
            if not item.inline:
                main, sub = item.mime_type.split("/")
                message.add_attachment(item.data, maintype=main, subtype=sub, filename=item.name)
        return message


def _data_url(mime: str, data: bytes) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


class ApprovalError(RuntimeError):
    pass


@dataclass
class Approval:
    """A single-use approval bound to one exact plan."""

    fingerprint: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    approved_at: float = field(default_factory=time.time)
    used: bool = False

    def matches(self, plan: Plan) -> bool:
        return not self.used and self.fingerprint == plan.fingerprint

    def consume(self, plan: Plan) -> None:
        if self.used:
            raise ApprovalError("This approval was already used. Review and approve again.")
        if self.fingerprint != plan.fingerprint:
            raise ApprovalError("The email changed after approval. Review and approve again.")
        self.used = True


def approve(plan: Plan, confirmed: bool) -> Approval:
    if not confirmed:
        raise ApprovalError("Confirm that you reviewed the email first.")
    if plan.errors:
        raise ApprovalError("Fix the listed problems before approving.")
    return Approval(plan.fingerprint)
