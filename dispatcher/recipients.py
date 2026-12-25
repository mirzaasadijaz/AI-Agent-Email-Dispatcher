"""Recipient parsing, validation and duplicate detection.

Names and addresses are only ever read from the user's input. A missing name stays missing.
"""
from __future__ import annotations

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from email_validator import EmailNotValidError, validate_email

MAX_LIST_BYTES = 2 * 1024 * 1024
MAX_ROWS = 10_000
MAX_NAME_LENGTH = 120
MAX_FIELD_LENGTH = 300

_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]+")
_ANGLE = re.compile(r"^(?P<name>.*?)<\s*(?P<email>[^<>]*)\s*>$", re.DOTALL)

EMAIL_HEADERS = {"email", "e-mail", "email address", "e-mail address", "mail", "recipient email"}
NAME_HEADERS = {"name", "full name", "recipient name", "recipient", "contact name", "contact"}
FIRST_HEADERS = {"first name", "firstname", "given name"}
LAST_HEADERS = {"last name", "lastname", "surname", "family name"}


class RecipientFileError(ValueError):
    """The uploaded list could not be read at all."""


@dataclass
class Recipient:
    email: str
    name: str = ""
    fields: Dict[str, str] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def key(self) -> str:
        return email_key(self.email)

    @property
    def label(self) -> str:
        return f"{self.name} <{self.email}>" if self.name else self.email


@dataclass(frozen=True)
class RejectedEntry:
    raw: str
    reason: str
    source: str = ""


@dataclass
class ParseResult:
    recipients: List[Recipient] = field(default_factory=list)
    invalid: List[RejectedEntry] = field(default_factory=list)
    duplicates: List[RejectedEntry] = field(default_factory=list)


def email_key(address: str) -> str:
    return address.strip().casefold()


def clean_text(value: object, limit: int = MAX_FIELD_LENGTH) -> str:
    """Collapse control characters so a value can never add a header line."""
    return " ".join(_CONTROL.sub(" ", str(value or "")).split())[:limit].strip()


def normalize_email(address: str) -> str:
    """Return the validated address or raise ValueError with a readable reason."""
    address = address.strip()
    if _CONTROL.search(address):
        raise ValueError("The address contains line breaks or control characters.")
    try:
        result = validate_email(address, check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError as exc:
        raise ValueError(str(exc)) from None
    return result.ascii_email or result.normalized


def parse_entry(raw: str) -> Recipient:
    """Parse ``Name <email>``, ``Name email`` or ``email``."""
    text = raw.strip().strip(",;").strip()
    match = _ANGLE.match(text)
    if match:
        name, address = match.group("name"), match.group("email")
    else:
        head, _, tail = text.rpartition(" ") if " " in text else ("", "", text)
        if "\t" in tail:
            head_tab, _, tail = tail.rpartition("\t")
            head = f"{head} {head_tab}"
        name, address = head, tail
        if "@" not in address:
            raise ValueError("No email address found.")
    name = clean_text(name, MAX_NAME_LENGTH).strip("\"'").strip()
    return Recipient(email=normalize_email(address), name=name)


def split_entries(text: str) -> List[str]:
    """Split on newlines, commas and semicolons, but not inside quotes or <...>."""
    entries: List[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        current, in_quote, in_angle = [], False, False
        balanced = line.count('"') % 2 == 0
        for char in line:
            if char == '"' and balanced:
                in_quote = not in_quote
            elif char == "<" and not in_quote:
                in_angle = True
            elif char == ">" and not in_quote:
                in_angle = False
            if char in ",;" and not in_quote and not in_angle:
                entries.append("".join(current))
                current = []
            else:
                current.append(char)
        entries.append("".join(current))
    return [entry.strip() for entry in entries if entry.strip()]


def _collect(
    candidates: Iterable[Tuple[str, Optional[Recipient], str]],
    existing: Iterable[Recipient],
    source: str,
) -> ParseResult:
    result = ParseResult()
    seen = {recipient.key for recipient in existing}
    for raw, recipient, error in candidates:
        raw = clean_text(raw, 200)
        if recipient is None:
            result.invalid.append(RejectedEntry(raw, error, source))
        elif recipient.key in seen:
            result.duplicates.append(RejectedEntry(recipient.email, "Already in the list.", source))
        else:
            seen.add(recipient.key)
            result.recipients.append(recipient)
    return result


def parse_text(text: str, existing: Iterable[Recipient] = (), source: str = "Manual entry") -> ParseResult:
    entries = split_entries(text)
    if len(entries) > MAX_ROWS:
        raise RecipientFileError(f"The list has more than {MAX_ROWS:,} entries.")
    candidates = []
    for entry in entries:
        try:
            candidates.append((entry, parse_entry(entry), ""))
        except ValueError as exc:
            candidates.append((entry, None, str(exc)))
    return _collect(candidates, existing, source)


def decode_list(data: bytes) -> str:
    if len(data) > MAX_LIST_BYTES:
        raise RecipientFileError(f"The file is larger than {MAX_LIST_BYTES // (1024 * 1024)} MB.")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif b"\x00" in data:
        raise RecipientFileError("This does not look like a text file.")
    else:
        encoding = "utf-8-sig"
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        if encoding == "utf-16":
            raise RecipientFileError("The file could not be decoded.") from None
        # Excel on Windows still saves plain "CSV" files in this encoding.
        return data.decode("cp1252", errors="replace")


def _header_key(value: str) -> str:
    return " ".join(clean_text(value).lower().replace("_", " ").split())


def parse_csv(text: str, existing: Iterable[Recipient] = (), source: str = "CSV file") -> ParseResult:
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max(",;\t|", key=first_line.count)
    if first_line.count(delimiter) == 0:
        delimiter = ","
    try:
        rows = [row for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
                if any(cell.strip() for cell in row)]
    except csv.Error as exc:
        raise RecipientFileError(f"The CSV file could not be read: {exc}") from None
    if not rows:
        raise RecipientFileError("The CSV file is empty.")
    if len(rows) > MAX_ROWS + 1:
        raise RecipientFileError(f"The list has more than {MAX_ROWS:,} rows.")

    headers = [_header_key(cell) for cell in rows[0]]
    email_column = next((i for i, h in enumerate(headers) if h in EMAIL_HEADERS), None)
    has_header = email_column is not None
    if not has_header:
        email_column = next((i for i, cell in enumerate(rows[0]) if "@" in cell), None)
        if email_column is None:
            raise RecipientFileError("No email column found. Add a header row with an 'Email' column.")
        headers = [""] * len(rows[0])

    def cell(row: List[str], index: Optional[int]) -> str:
        return row[index].strip() if index is not None and index < len(row) else ""

    def find(options: set) -> Optional[int]:
        return next((i for i, h in enumerate(headers) if h in options), None)

    if has_header:
        name_col, first_col, last_col = find(NAME_HEADERS), find(FIRST_HEADERS), find(LAST_HEADERS)
    else:
        others = [i for i in range(len(rows[0])) if i != email_column]
        name_col, first_col, last_col = (others[0] if others else None), None, None
    used = {email_column, name_col, first_col, last_col}

    candidates = []
    for row in rows[1:] if has_header else rows:
        raw = delimiter.join(row)
        address = cell(row, email_column)
        if not address:
            candidates.append((raw, None, "The email column is empty."))
            continue
        try:
            recipient = parse_entry(address)
        except ValueError as exc:
            candidates.append((raw, None, str(exc)))
            continue
        name = cell(row, name_col) or f"{cell(row, first_col)} {cell(row, last_col)}"
        recipient.name = clean_text(name, MAX_NAME_LENGTH) or recipient.name
        recipient.fields = {
            headers[i]: clean_text(value)
            for i, value in enumerate(row)
            if i < len(headers) and i not in used and headers[i] and value.strip()
        }
        candidates.append((raw, recipient, ""))
    return _collect(candidates, existing, source)


def parse_upload(filename: str, data: bytes, existing: Iterable[Recipient] = ()) -> ParseResult:
    extension = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    text = decode_list(data)
    source = clean_text(filename, 100)
    if extension == "csv":
        return parse_csv(text, existing, source)
    if extension == "txt":
        return parse_text(text, existing, source)
    raise RecipientFileError("Upload a .txt or .csv file.")


def search(recipients: Iterable[Recipient], query: str) -> List[Recipient]:
    needle = query.strip().casefold()
    if not needle:
        return list(recipients)
    return [
        r for r in recipients
        if needle in r.name.casefold() or needle in r.email.casefold()
        or any(needle in value.casefold() for value in r.fields.values())
    ]


def update_recipient(recipients: List[Recipient], recipient_id: str, name: str, email: str) -> None:
    """Edit in place. Raises ValueError for a bad or already used address."""
    address = normalize_email(email)
    target = next(r for r in recipients if r.id == recipient_id)
    if any(r.key == email_key(address) for r in recipients if r.id != recipient_id):
        raise ValueError(f"{address} is already in the list.")
    target.email = address
    target.name = clean_text(name, MAX_NAME_LENGTH)
