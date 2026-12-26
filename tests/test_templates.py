import pytest

from dispatcher.html_safety import sandboxed_preview
from dispatcher.signature import DEMO_SIGNATURE, Signature, prepare_photo, render_html, render_text, validate_signature
from dispatcher.templates import (
    BUILTIN_TEMPLATES,
    CUSTOM_STARTER,
    TemplateRenderer,
    body_to_html,
    decode_template,
    plain_text,
    validate_template,
)
from tests.conftest import image_bytes


@pytest.mark.parametrize("name", BUILTIN_TEMPLATES)
def test_builtin_templates_render_everything(name):
    source = BUILTIN_TEMPLATES[name]
    check = validate_template(source)
    assert check.ok and not check.warnings
    html = TemplateRenderer(source).render("<p>Body text</p>", "A & B", render_html(DEMO_SIGNATURE), "Aura")
    assert html.count("Body text") == 1
    assert html.count("Asad Ijaz") == 1
    assert "{{" not in html and "}}" not in html


def test_builtin_layouts_are_table_based_with_inline_styles():
    for name, source in list(BUILTIN_TEMPLATES.items())[1:]:
        html = TemplateRenderer(source).render("x", "s")
        assert '<table role="presentation"' in html, name
        assert "max-width:600px" in html, name


def test_custom_theme_keeps_body_style_and_exact_placeholder():
    html = TemplateRenderer(CUSTOM_STARTER).render("<p>Hello</p>", "s")
    assert "background-color: #f4f7f6" in html.split("<body")[1].split(">")[0]
    assert "<p>Hello</p>" in html
    assert "Company Newsletter" in html


@pytest.mark.parametrize("source", [
    "", "<p>no placeholder</p>", "<p>{{ content }}</p>", "<!-- {{content}} -->",
    '<a title="{{content}}">x</a>', "<script>{{content}}</script>", "<style>{{content}}</style>",
])
def test_templates_without_a_visible_placeholder_fail(source):
    assert not validate_template(source).ok


def test_unsafe_html_is_removed_from_templates_and_content():
    source = (
        "<html><head><style>@import url(https://evil.example/x.css);</style></head>"
        "<body onload='x()'><script>alert(1)</script><iframe src='https://evil.example'></iframe>"
        "<a href='javascript:alert(1)'>a</a><p style='width:expression(alert(1))'>{{content}}</p></body></html>"
    )
    check = validate_template(source)
    assert check.ok and "Removed for safety" in check.warnings[0]
    html = TemplateRenderer(source).render("<img src=x onerror=alert(1)><form>f</form>ok", "s").lower()
    for bad in ("script", "iframe", "onload", "onerror", "javascript", "expression", "@import", "<form"):
        assert bad not in html
    assert "ok" in html


def test_content_cannot_break_out_of_an_attribute():
    source = '<div title="{{subject}}">{{content}}</div>'
    html = TemplateRenderer(source).render("x", '"><script>alert(1)</script>')
    assert "<script" not in html


def test_content_that_looks_like_a_token_is_left_alone():
    html = TemplateRenderer("<p>{{content}}</p><p>{{company}}</p>").render("{{company}}", "s", company="Aura")
    assert html.count("Aura") == 1


def test_media_queries_survive():
    assert "@media only screen" in TemplateRenderer(BUILTIN_TEMPLATES["Project update"]).render("x", "s")


def test_markdown_keeps_signature_lines_apart():
    assert body_to_html("Best regards,\nAsad") == "<p>Best regards,<br />\nAsad</p>"


def test_plain_text_version_has_no_markdown_marks():
    source = "**Bold** and [site](https://example.com), 2 ** 3, [Recipient Name]"
    assert plain_text(source) == "Bold and site (https://example.com), 2 ** 3, [Recipient Name]"


def test_upload_decoding():
    assert decode_template("\ufeff<p>é</p>".encode()) == "<p>é</p>"
    with pytest.raises(ValueError):
        decode_template(b"\x00\x00")


def test_preview_is_sandboxed():
    html = sandboxed_preview("<!DOCTYPE html><html><head></head><body>\"'</body></html>")
    assert 'sandbox=""' in html
    assert "Content-Security-Policy" in html
    assert "&lt;body&gt;" in html


def test_signature_output_and_validation():
    html, text = render_html(DEMO_SIGNATURE), render_text(DEMO_SIGNATURE)
    for url in ("https://asadijaz.xyz", "https://github.com/mirzaasadijaz"):
        assert url in html and url in text
    bad = Signature(full_name="<b>x</b>", portfolio_url="javascript:alert(1)", email="nope")
    assert len(validate_signature(bad)) == 2
    assert "javascript" not in render_html(bad) and "<b>" not in render_html(bad)
    assert render_html(Signature()) == ""


def test_signature_photo_is_validated_and_shrunk():
    photo = prepare_photo(image_bytes(size=(2000, 1000)))
    assert len(photo) < 20_000
    assert f"cid:{'signature-photo'}" in render_html(Signature(full_name="A", photo_b64=photo))
    with pytest.raises(ValueError):
        prepare_photo(b"<svg onload=alert(1)>")
