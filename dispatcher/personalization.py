"""Placeholder handling for subjects and bodies.

Sender placeholders ([Your Name], [Your Title/Company]) are the same for everyone.
Recipient placeholders ([Recipient Name], [Recipient Company], ...) are filled per person.
"""
from __future__ import annotations

import re
from typing import Callable, List

from dispatcher.recipients import Recipient

FALLBACK_NAME = "there"
FALLBACK_SENDER = "The Team"

# Broad enough to catch variations such as "[Client Name]". Always checked before the
# sender patterns, so "[Recipient Name]" is never taken for a sender placeholder.
RECIPIENT_NAME_PATTERN = re.compile(
    r"\[[^\[\]]*?\b(?:recipient|client|customer)\s*name\b[^\[\]]*?\]", re.IGNORECASE
)
RECIPIENT_FIELD_PATTERN = re.compile(r"\[\s*recipient\s+([^\[\]]{1,60}?)\s*\]", re.IGNORECASE)
_ANY_RECIPIENT_PATTERN = re.compile(
    f"{RECIPIENT_NAME_PATTERN.pattern}|{RECIPIENT_FIELD_PATTERN.pattern}", re.IGNORECASE
)
SENDER_COMPANY_PATTERN = re.compile(
    r"\[(?!\s*(?:recipient|client|customer))[^\[\]]*?\bcompany\s+name\b[^\[\]]*?\]", re.IGNORECASE
)
SENDER_NAME_PATTERN = re.compile(
    r"\[(?!\s*(?:recipient|client|customer))[^\[\]]*?\bname\b[^\[\]]*?\]", re.IGNORECASE
)
SENDER_TITLE_PATTERN = re.compile(
    r"\[(?!\s*(?:recipient|client|customer))[^\[\]]*?\b(?:title|company|role)\b[^\[\]]*?\]", re.IGNORECASE
)
# "(?!\()" leaves Markdown links such as [our site](https://...) alone.
STRAY_BRACKET_PATTERN = re.compile(r"\[([^\[\]]{1,80})\](?!\()")


def _is_link(text: str, match: re.Match) -> bool:
    return text[match.end():match.end() + 1] == "("


def fill_sender(text: str, name: str, title: str = "", company: str = "") -> str:
    """Fill sender placeholders. ``title`` may already be a combined 'Title | Company'."""
    signature_name = name.strip() or FALLBACK_SENDER
    combined = " | ".join(part for part in (title.strip(), company.strip()) if part)

    def replace(pattern: re.Pattern, value: str, source: str) -> str:
        return pattern.sub(lambda m: m.group(0) if _is_link(source, m) else value, source)

    text = replace(SENDER_COMPANY_PATTERN, company.strip() or title.strip(), text)
    text = replace(SENDER_NAME_PATTERN, signature_name, text)
    return replace(SENDER_TITLE_PATTERN, combined, text)


def strip_stray_brackets(text: str) -> str:
    """Drop brackets the AI invented, keeping their text and all recipient placeholders."""

    def strip(match: re.Match) -> str:
        whole = match.group(0)
        if RECIPIENT_NAME_PATTERN.fullmatch(whole) or RECIPIENT_FIELD_PATTERN.fullmatch(whole):
            return whole
        return match.group(1)

    return STRAY_BRACKET_PATTERN.sub(strip, text)


def field_value(recipient: Recipient, field_name: str) -> str:
    key = " ".join(field_name.lower().replace("_", " ").split())
    if key == "email":
        return recipient.email
    if key == "first name":
        return recipient.name.split()[0] if recipient.name else FALLBACK_NAME
    return recipient.fields.get(key, "")


def fill_recipient(text: str, recipient: Recipient, wrap: Callable[[str], str] = lambda v: v) -> str:
    """Fill recipient placeholders in one pass, so filled values are never re-scanned."""

    def replace(match: re.Match) -> str:
        whole = match.group(0)
        if RECIPIENT_NAME_PATTERN.fullmatch(whole):
            return wrap(recipient.name or FALLBACK_NAME)
        value = field_value(recipient, RECIPIENT_FIELD_PATTERN.fullmatch(whole).group(1))
        return wrap(value) if value else whole

    return _ANY_RECIPIENT_PATTERN.sub(replace, text)


def missing_fields(text: str, recipient: Recipient) -> List[str]:
    """Recipient placeholders in ``text`` that this recipient has no value for."""
    missing = []
    for match in RECIPIENT_FIELD_PATTERN.finditer(text):
        if RECIPIENT_NAME_PATTERN.fullmatch(match.group(0)):
            continue
        if not field_value(recipient, match.group(1)) and match.group(0) not in missing:
            missing.append(match.group(0))
    return missing


def unknown_placeholders(text: str) -> List[str]:
    """Bracketed text nobody will fill in. Shown as a warning before approval."""
    found = []
    for match in STRAY_BRACKET_PATTERN.finditer(text):
        whole = match.group(0)
        if RECIPIENT_NAME_PATTERN.fullmatch(whole) or RECIPIENT_FIELD_PATTERN.fullmatch(whole):
            continue
        if whole not in found:
            found.append(whole)
    return found
