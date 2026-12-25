"""Reusable professional signatures."""
from __future__ import annotations

import base64
import html
import io
from dataclasses import asdict, dataclass
from typing import List, Tuple
from urllib.parse import urlsplit

from PIL import Image, ImageOps

from dispatcher.recipients import clean_text, normalize_email

PHOTO_CID = "signature-photo"
MAX_PHOTO_BYTES = 5 * 1024 * 1024
_LINKS: Tuple[Tuple[str, str], ...] = (
    ("portfolio_url", "Portfolio"),
    ("linkedin_url", "LinkedIn"),
    ("github_url", "GitHub"),
)


@dataclass
class Signature:
    full_name: str = ""
    title: str = ""
    company: str = ""
    portfolio_url: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    email: str = ""
    photo_b64: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Signature":
        return cls(**{key: str(data.get(key) or "") for key in cls.__dataclass_fields__})

    @property
    def is_empty(self) -> bool:
        return not any(self.to_dict().values())

    @property
    def photo(self) -> bytes:
        return base64.b64decode(self.photo_b64) if self.photo_b64 else b""


# Public profile details only, loaded when the user asks for the demo signature.
DEMO_SIGNATURE = Signature(
    full_name="Asad Ijaz",
    title="Data Scientist",
    portfolio_url="https://asadijaz.xyz",
    linkedin_url="https://www.linkedin.com/in/asad-ijaz-data-scientist/",
    github_url="https://github.com/mirzaasadijaz",
)


def check_url(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if "://" not in value:
        value = f"https://{value}"
    try:
        parts = urlsplit(value)
        valid = parts.scheme in {"http", "https"} and "." in (parts.hostname or "")
    except ValueError:
        valid = False
    if not valid or any(c.isspace() or c in "\"'<>" for c in value):
        raise ValueError("Enter a full web address starting with https://")
    return value


def validate_signature(signature: Signature) -> List[str]:
    errors = []
    for attribute, label in _LINKS:
        try:
            check_url(getattr(signature, attribute))
        except ValueError as exc:
            errors.append(f"{label}: {exc}")
    if signature.email.strip():
        try:
            normalize_email(signature.email)
        except ValueError as exc:
            errors.append(f"Email: {exc}")
    return errors


def prepare_photo(data: bytes) -> str:
    """Validate a profile picture and shrink it to a small square JPEG."""
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError("The profile image is larger than 5 MB.")
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("The profile image has too many pixels.")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            background.alpha_composite(image)
            photo = ImageOps.fit(background.convert("RGB"), (160, 160))
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("The profile image is not a valid PNG, JPG or WebP file.") from None
    output = io.BytesIO()
    photo.save(output, "JPEG", quality=88)
    return base64.b64encode(output.getvalue()).decode()


def _safe_links(signature: Signature) -> List[Tuple[str, str]]:
    links = []
    for attribute, label in _LINKS:
        try:
            url = check_url(getattr(signature, attribute))
        except ValueError:
            continue
        if url:
            links.append((label, url))
    return links


def render_html(signature: Signature) -> str:
    if signature.is_empty:
        return ""
    esc = lambda value: html.escape(clean_text(value), quote=True)  # noqa: E731
    role = " | ".join(esc(v) for v in (signature.title, signature.company) if v.strip())
    links = [
        f'<a href="{html.escape(url, quote=True)}" style="color:#1d5fbf;text-decoration:none;">{label}</a>'
        for label, url in _safe_links(signature)
    ]
    if signature.email.strip():
        links.append(
            f'<a href="mailto:{esc(signature.email)}" style="color:#1d5fbf;text-decoration:none;">'
            f"{esc(signature.email)}</a>"
        )
    lines = []
    if signature.full_name.strip():
        lines.append(f'<strong style="font-size:15px;color:#16202e;">{esc(signature.full_name)}</strong>')
    if role:
        lines.append(f'<span style="color:#5a6676;">{role}</span>')
    if links:
        lines.append(" &nbsp;&middot;&nbsp; ".join(links))
    photo = (
        f'<td width="80" valign="top" style="padding:0 16px 0 0;"><img src="cid:{PHOTO_CID}" width="64" '
        f'height="64" alt="{esc(signature.full_name) or "Profile photo"}" '
        'style="display:block;border-radius:32px;"></td>'
        if signature.photo_b64 else ""
    )
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin-top:24px;">'
        f'<tr>{photo}<td valign="top" style="font-family:Arial,Helvetica,sans-serif;font-size:13px;'
        f'line-height:20px;color:#333333;">{"<br>".join(lines)}</td></tr></table>'
    )


def render_text(signature: Signature) -> str:
    role = " | ".join(clean_text(v) for v in (signature.title, signature.company) if v.strip())
    lines = [clean_text(signature.full_name), role]
    lines += [f"{label}: {url}" for label, url in _safe_links(signature)]
    lines.append(clean_text(signature.email))
    return "\n".join(line for line in lines if line)
