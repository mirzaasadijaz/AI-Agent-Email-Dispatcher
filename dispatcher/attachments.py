"""Attachment validation. The file's bytes decide its type, not its name."""
from __future__ import annotations

import hashlib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from typing import Iterable, List

from PIL import Image

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 18 * 1024 * 1024  # stays under a 25 MB message once base64 encoded
MAX_FILES = 10
MAX_PIXELS = 60_000_000

IMAGE_TYPES = {"PNG": ("image/png", ".png"), "JPEG": ("image/jpeg", ".jpg"),
               "GIF": ("image/gif", ".gif"), "WEBP": ("image/webp", ".webp")}
IMAGE_EXTENSIONS = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "gif": "GIF", "webp": "WEBP"}
_OFFICE = {
    "docx": ("word/", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": ("xl/", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "pptx": ("ppt/", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
}
ALLOWED_EXTENSIONS = [*IMAGE_EXTENSIONS, "pdf", *_OFFICE, "txt", "csv"]


class AttachmentError(ValueError):
    pass


@dataclass
class Attachment:
    name: str
    data: bytes = field(repr=False)
    mime_type: str
    inline: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def is_image(self) -> bool:
        return self.mime_type.startswith("image/")

    @property
    def content_id(self) -> str:
        return f"image-{self.id}"

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def safe_filename(name: str) -> str:
    base = re.split(r"[\\/]", name)[-1]
    base = re.sub(r"[^\w.\- ()]+", "_", base).strip(" .")
    stem, dot, extension = base.rpartition(".")
    if not dot:
        return base[:100] or "attachment"
    return f"{stem[:90] or 'attachment'}.{extension[:10]}"


def _check_image(data: bytes, extension: str) -> str:
    try:
        with Image.open(io.BytesIO(data), formats=tuple(IMAGE_TYPES)) as image:
            actual = image.format
            if image.width * image.height > MAX_PIXELS:
                raise AttachmentError("The image has too many pixels.")
            image.verify()
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise AttachmentError("The file is not a valid image.") from None
    if actual != IMAGE_EXTENSIONS[extension]:
        raise AttachmentError(f"The file is named .{extension} but contains a {actual} image.")
    return IMAGE_TYPES[actual][0]


def _check_office(data: bytes, extension: str) -> str:
    folder, mime = _OFFICE[extension]
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
    except zipfile.BadZipFile:
        names = []
    if "[Content_Types].xml" not in names or not any(n.startswith(folder) for n in names):
        raise AttachmentError(f"The file is not a valid .{extension} document.")
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise AttachmentError("Documents that contain macros are not allowed.")
    return mime


def validate_attachment(name: str, data: bytes, inline: bool = False) -> Attachment:
    filename = safe_filename(name)
    extension = filename.lower().rpartition(".")[2]
    if extension not in ALLOWED_EXTENSIONS:
        raise AttachmentError("Allowed types: " + ", ".join(ALLOWED_EXTENSIONS) + ".")
    if not data:
        raise AttachmentError("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise AttachmentError(f"The file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    if extension in IMAGE_EXTENSIONS:
        mime = _check_image(data, extension)
    elif extension == "pdf":
        if not data.startswith(b"%PDF-"):
            raise AttachmentError("The file is not a valid PDF.")
        mime = "application/pdf"
    elif extension in _OFFICE:
        mime = _check_office(data, extension)
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise AttachmentError("Text attachments must be UTF-8.") from None
        if "\x00" in text:
            raise AttachmentError("The file is not plain text.")
        mime = "text/csv" if extension == "csv" else "text/plain"
    return Attachment(filename, data, mime, inline=inline and mime.startswith("image/"))


def image_from_bytes(data: bytes, stem: str = "ai_generated_image") -> Attachment:
    """Wrap generated image bytes, naming the file after its real format."""
    try:
        with Image.open(io.BytesIO(data), formats=tuple(IMAGE_TYPES)) as image:
            extension = IMAGE_TYPES[image.format][1]
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise AttachmentError("The generated file is not a valid image.") from None
    return validate_attachment(stem + extension, data)


def check_total(attachments: Iterable[Attachment]) -> List[str]:
    items = list(attachments)
    errors = []
    if len(items) > MAX_FILES:
        errors.append(f"Attach at most {MAX_FILES} files.")
    total = sum(len(a.data) for a in items)
    if total > MAX_TOTAL_BYTES:
        errors.append(
            f"Attachments total {total / 1048576:.1f} MB. The limit is {MAX_TOTAL_BYTES // 1048576} MB."
        )
    return errors
