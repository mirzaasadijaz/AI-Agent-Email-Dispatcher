"""Built-in email layouts, custom HTML themes and rendering.

``{{content}}`` marks where the message goes and is required in every custom theme.
``{{signature}}``, ``{{subject}}``, ``{{company}}`` and ``{{year}}`` are optional.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List

import markdown

from dispatcher.html_safety import build_document, split_document, visible_text

CONTENT = "{{content}}"
TOKENS = ("content", "signature", "subject", "company", "year")
MAX_TEMPLATE_BYTES = 512 * 1024
GMAIL_CLIP_BYTES = 102 * 1024
_TOKEN = re.compile(r"\{\{(" + "|".join(TOKENS) + r")\}\}")
_ANY_TOKEN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")

SIMPLE_NAME = "Simple (Default)"
SIMPLE_TEMPLATE = (
    "<html><head></head><body style='font-family: sans-serif; font-size: 14px; color: #333;'>"
    "{{content}}{{signature}}</body></html>"
)

# The starting point the app has always offered in the custom HTML editor.
CUSTOM_STARTER = """<html>
<body style='background-color: #f4f7f6; padding: 30px; font-family: Arial, sans-serif;'>
  <div style='max-width: 600px; margin: auto; background: #ffffff; padding: 30px; border-radius: 8px;'>
    <div style='text-align: center; margin-bottom: 20px;'>
       <h2 style='color: #2c3e50;'>Company Newsletter</h2>
       <hr style='border: 1px solid #eee;'/>
    </div>
    <div style='color: #444; line-height: 1.6;'>
      {{content}}
    </div>
    <div style='text-align: center; margin-top: 30px; font-size: 12px; color: #888;'>
       <hr style='border: 1px solid #eee;'/>
       © {{year}} Your Company Name. All rights reserved.
    </div>
  </div>
</body>
</html>"""


def _shell(rows: str, background: str = "#eef1f5") -> str:
    """Single-column, 600px, table-based layout that shrinks on phones."""
    return f"""<html>
<head>
<style>
@media only screen and (max-width: 620px) {{
  .outer {{ padding: 0 !important; }}
  .pad {{ padding-left: 22px !important; padding-right: 22px !important; }}
}}
</style>
</head>
<body style="margin:0;padding:0;background-color:{background};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="{background}">
<tr><td class="outer" align="center" style="padding:32px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff" style="max-width:600px;background-color:#ffffff;">
{rows}
</table>
</td></tr>
</table>
</body>
</html>"""


_BODY = "font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:24px;color:#2b3442;"
_SMALL = "font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:18px;"

INTRODUCTION = _shell(f"""<tr><td class="pad" style="padding:28px 40px 0 40px;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;color:#12355b;">{{{{company}}}}</td></tr>
<tr><td class="pad" style="padding:20px 40px 0 40px;font-family:Georgia,'Times New Roman',serif;font-size:26px;line-height:33px;color:#12355b;">{{{{subject}}}}</td></tr>
<tr><td class="pad" style="padding:18px 40px 8px 40px;{_BODY}">{{{{content}}}}</td></tr>
<tr><td class="pad" style="padding:0 40px 36px 40px;">{{{{signature}}}}</td></tr>""")

FOLLOW_UP = _shell(f"""<tr><td class="pad" style="padding:36px 40px 4px 40px;{_BODY}">{{{{content}}}}</td></tr>
<tr><td class="pad" style="padding:0 40px 32px 40px;">{{{{signature}}}}</td></tr>
<tr><td class="pad" bgcolor="#f0f7f4" style="padding:14px 40px;background-color:#f0f7f4;{_SMALL}color:#2f6b57;">You can reply directly to this email.</td></tr>""", "#ffffff")

PROJECT_UPDATE = _shell(f"""<tr><td class="pad" bgcolor="#1f3a5f" style="padding:24px 40px;background-color:#1f3a5f;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
<tr><td style="{_SMALL}color:#c5d3e4;">Project update</td></tr>
<tr><td style="padding-top:4px;font-family:Arial,Helvetica,sans-serif;font-size:21px;line-height:28px;font-weight:bold;color:#ffffff;">{{{{subject}}}}</td></tr>
</table></td></tr>
<tr><td class="pad" style="padding:28px 40px 8px 40px;{_BODY}">{{{{content}}}}</td></tr>
<tr><td class="pad" style="padding:0 40px 32px 40px;">{{{{signature}}}}</td></tr>""")

NEWSLETTER = _shell(f"""<tr><td class="pad" align="center" style="padding:34px 40px 20px 40px;border-bottom:3px solid #b4472e;font-family:Georgia,'Times New Roman',serif;font-size:28px;line-height:36px;color:#2a2320;">{{{{subject}}}}</td></tr>
<tr><td class="pad" style="padding:28px 40px 8px 40px;font-family:Georgia,'Times New Roman',serif;font-size:16px;line-height:26px;color:#3a322e;">{{{{content}}}}</td></tr>
<tr><td class="pad" style="padding:0 40px 28px 40px;">{{{{signature}}}}</td></tr>
<tr><td class="pad" align="center" bgcolor="#f7f2ee" style="padding:18px 40px;background-color:#f7f2ee;{_SMALL}color:#6f625b;">&copy; {{{{year}}}} {{{{company}}}}</td></tr>""", "#efe7e1")

PROPOSAL = _shell(f"""<tr><td class="pad" style="padding:32px 40px 18px 40px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
<td width="5" bgcolor="#0f766e" style="background-color:#0f766e;font-size:0;line-height:0;">&nbsp;</td>
<td style="padding-left:16px;">
<div style="{_SMALL}color:#0f766e;">Proposal {{{{company}}}}</div>
<div style="font-family:Arial,Helvetica,sans-serif;font-size:23px;line-height:30px;font-weight:bold;color:#14302d;">{{{{subject}}}}</div>
</td></tr></table></td></tr>
<tr><td class="pad" style="padding:6px 40px 8px 40px;{_BODY}">{{{{content}}}}</td></tr>
<tr><td class="pad" style="padding:0 40px 32px 40px;border-bottom:5px solid #0f766e;">{{{{signature}}}}</td></tr>""")

BUILTIN_TEMPLATES: Dict[str, str] = {
    SIMPLE_NAME: SIMPLE_TEMPLATE,
    "Business introduction": INTRODUCTION,
    "Customer follow-up": FOLLOW_UP,
    "Project update": PROJECT_UPDATE,
    "Professional newsletter": NEWSLETTER,
    "Service proposal": PROPOSAL,
}


@dataclass
class TemplateCheck:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def decode_template(data: bytes) -> str:
    if len(data) > MAX_TEMPLATE_BYTES:
        raise ValueError(f"The HTML file is larger than {MAX_TEMPLATE_BYTES // 1024} KB.")
    if b"\x00" in data:
        raise ValueError("This does not look like an HTML file.")
    return data.decode("utf-8-sig", errors="replace")


def validate_template(source: str) -> TemplateCheck:
    check = TemplateCheck()
    if not source.strip():
        check.errors.append("The template is empty.")
        return check
    if len(source.encode("utf-8")) > MAX_TEMPLATE_BYTES:
        check.errors.append(f"The template is larger than {MAX_TEMPLATE_BYTES // 1024} KB.")
        return check
    if CONTENT not in source:
        check.errors.append("Add {{content}} where the email body should appear.")
        return check
    document = split_document(source)
    if CONTENT not in visible_text(document.body):
        check.errors.append("{{content}} must sit in the visible part of the body, not inside a tag or a comment.")
    if document.body.count(CONTENT) > 1:
        check.warnings.append("{{content}} appears more than once, so the message will repeat.")
    if document.dropped:
        check.warnings.append("Removed for safety when sending: " + ", ".join(document.dropped) + ".")
    unknown = sorted({m.group(0) for m in _ANY_TOKEN.finditer(document.body) if not _TOKEN.fullmatch(m.group(0))})
    if unknown:
        check.warnings.append("These tokens are not recognised and will be sent as text: " + ", ".join(unknown))
    return check


def body_to_html(text: str) -> str:
    # nl2br keeps "Best regards,<newline>Name" on separate lines.
    return markdown.markdown(text, extensions=["nl2br", "sane_lists", "tables"])


def plain_text(text: str) -> str:
    """The plain-text version of a Markdown body: no ** marks, and links written out."""
    text = re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"\1", text)
    return re.sub(r"\[([^\[\]]+)\]\((https?://[^\s()]+)\)", r"\1 (\2)", text)


class TemplateRenderer:
    """Splits a template once and renders it for many recipients."""

    def __init__(self, source: str) -> None:
        self.document = split_document(source)
        self.has_signature = "{{signature}}" in self.document.body

    def render(self, content_html: str, subject: str, signature_html: str = "", company: str = "") -> str:
        if signature_html and not self.has_signature:
            content_html += signature_html
        values = {
            "content": content_html,
            "signature": signature_html,
            "subject": html.escape(subject, quote=True),
            "company": html.escape(company, quote=True),
            "year": str(datetime.now(timezone.utc).year),
        }
        filled = _TOKEN.sub(lambda match: values[match.group(1)], self.document.body)
        return build_document(self.document, filled, title=subject)
