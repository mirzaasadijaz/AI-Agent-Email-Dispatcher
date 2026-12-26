import io
import zipfile

import pytest

from dispatcher.attachments import (
    MAX_FILE_BYTES,
    Attachment,
    AttachmentError,
    check_total,
    image_from_bytes,
    safe_filename,
    validate_attachment,
)
from tests.conftest import image_bytes


def office(folder, extra=()):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name in ("[Content_Types].xml", f"{folder}/document.xml", *extra):
            archive.writestr(name, "x")
    return output.getvalue()


@pytest.mark.parametrize("name, data, mime", [
    ("a.png", image_bytes("PNG"), "image/png"),
    ("a.JPG", image_bytes("JPEG"), "image/jpeg"),
    ("a.pdf", b"%PDF-1.7 ...", "application/pdf"),
    ("a.csv", b"a,b", "text/csv"),
])
def test_accepted_files(name, data, mime):
    assert validate_attachment(name, data).mime_type == mime


def test_office_documents():
    assert validate_attachment("a.docx", office("word")).mime_type.endswith("wordprocessingml.document")
    with pytest.raises(AttachmentError, match="macros"):
        validate_attachment("a.docx", office("word", ["word/vbaProject.bin"]))


@pytest.mark.parametrize("name, data", [
    ("a.exe", b"MZ"), ("a.svg", b"<svg/>"), ("a.html", b"<p>"), ("noextension", b"x"),
    ("a.png", b"not an image"), ("a.png", image_bytes("JPEG")), ("a.png", image_bytes("PNG")[:60]),
    ("a.pdf", b"MZ"), ("a.docx", b"PK\x03\x04"), ("a.txt", b"\xff\xfe\x00"), ("a.txt", b""),
    ("big.txt", b"a" * (MAX_FILE_BYTES + 1)),
])
def test_refused_files(name, data):
    with pytest.raises(AttachmentError):
        validate_attachment(name, data)


def test_filenames_are_made_safe():
    assert safe_filename("../../etc/pass\r\nwd.png") == "pass_wd.png"
    assert safe_filename("C:\\x\\report.pdf") == "report.pdf"


def test_total_size_limit():
    big = Attachment("a.txt", b"a" * MAX_FILE_BYTES, "text/plain")
    assert check_total([big]) == []
    assert "limit" in check_total([big, big])[0]


def test_generated_image_is_named_after_its_real_format():
    assert image_from_bytes(image_bytes("PNG")).name == "ai_generated_image.png"
    with pytest.raises(AttachmentError):
        image_from_bytes(b"nope")


def test_only_images_can_be_inline():
    assert not validate_attachment("a.pdf", b"%PDF-", inline=True).inline
