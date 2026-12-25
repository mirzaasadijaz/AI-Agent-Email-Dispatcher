"""Allow-list sanitising for email HTML.

Email markup is sanitised once, after every value has been filled in, so nothing that
arrives through a template, the body, a name or a signature can skip the check.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

import nh3

ALLOWED_TAGS = {
    "a", "abbr", "b", "blockquote", "br", "caption", "center", "code", "col", "colgroup", "dd", "del",
    "div", "dl", "dt", "em", "figcaption", "figure", "font", "h1", "h2", "h3", "h4", "h5", "h6", "hr",
    "i", "img", "ins", "li", "mark", "ol", "p", "pre", "s", "small", "span", "strike", "strong", "sub",
    "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul", "header", "footer",
    "section", "article", "main",
}
_COMMON = {"style", "class", "id", "align", "valign", "width", "height", "bgcolor", "dir", "lang", "title", "role"}
ALLOWED_ATTRIBUTES = {
    "*": _COMMON,
    "a": {"href", "target", "name"},
    "img": {"src", "alt", "border"},
    "table": {"cellpadding", "cellspacing", "border"},
    "td": {"colspan", "rowspan", "nowrap"},
    "th": {"colspan", "rowspan", "nowrap", "scope"},
    "font": {"color", "face", "size"},
    "col": {"span"},
    "ol": {"start", "type"},
    "hr": {"size", "color", "noshade"},
}
URL_SCHEMES = {"http", "https", "mailto", "tel", "cid"}
DROP_WITH_CONTENT = {"script", "style", "title", "noscript", "template", "iframe", "object", "svg", "math", "form"}

_UNSAFE_CSS = re.compile(
    r"expression\s*\(|javascript\s*:|vbscript\s*:|data\s*:|@import|behaviou?r\s*:|-moz-binding|\\|<|/\*", re.IGNORECASE
)


def css_is_safe(css: str) -> bool:
    # Backslashes and comments are refused because both can hide the other patterns.
    return not _UNSAFE_CSS.search(css)


def _filter_attribute(tag: str, attribute: str, value: str) -> Optional[str]:
    if attribute == "style" and not css_is_safe(value):
        return None
    return value


def sanitize_fragment(fragment: str) -> str:
    return nh3.clean(
        fragment,
        tags=ALLOWED_TAGS,
        clean_content_tags=DROP_WITH_CONTENT,
        attributes=ALLOWED_ATTRIBUTES,
        attribute_filter=_filter_attribute,
        url_schemes=URL_SCHEMES,
        link_rel=None,
        strip_comments=True,
    )


@dataclass
class EmailDocument:
    """A template split into the parts that survive sanitising."""

    body: str
    body_attributes: Dict[str, str] = field(default_factory=dict)
    styles: List[str] = field(default_factory=list)
    dropped: List[str] = field(default_factory=list)


class _Scanner(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self.line_offsets = [0]
        for index, char in enumerate(source):
            if char == "\n":
                self.line_offsets.append(index + 1)
        self.body_start: Optional[int] = None
        self.body_end: Optional[int] = None
        self.body_attributes: Dict[str, str] = {}
        self.styles: List[str] = []
        self.risky: List[str] = []
        self._in_style = False

    def _position(self) -> int:
        line, column = self.getpos()
        return self.line_offsets[line - 1] + column

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag == "body" and self.body_start is None:
            self.body_start = self._position() + len(self.get_starttag_text() or "")
            self.body_attributes = {
                name: value or "" for name, value in attrs if name in {"style", "bgcolor", "dir", "lang"}
            }
        elif tag == "style":
            self._in_style = True
            self.styles.append("")
        elif tag in {"script", "iframe", "object", "embed", "form", "svg", "input", "button", "video", "audio"}:
            self.risky.append(f"<{tag}>")
        for name, value in attrs:
            if name.startswith("on"):
                self.risky.append(name)
            elif name in {"href", "src"} and re.match(r"\s*(javascript|vbscript|data)\s*:", value or "", re.I):
                self.risky.append(f"{name}={(value or '').split(':')[0].strip()}:")

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._in_style = False
        elif tag == "body":
            self.body_end = self._position()

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self.styles[-1] += data


def split_document(source: str) -> EmailDocument:
    scanner = _Scanner(source)
    scanner.feed(source)
    scanner.close()
    dropped = list(dict.fromkeys(scanner.risky))
    styles = []
    for css in scanner.styles:
        if css_is_safe(re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)):
            styles.append(re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL).strip())
        else:
            dropped.append("unsafe CSS in <style>")
    attributes = dict(scanner.body_attributes)
    if not css_is_safe(attributes.get("style", "")):
        attributes.pop("style")
        dropped.append("unsafe CSS on <body>")
    body = source if scanner.body_start is None else source[scanner.body_start:scanner.body_end]
    return EmailDocument(body=body, body_attributes=attributes, styles=styles, dropped=dropped)


def build_document(document: EmailDocument, inner_html: str, title: str = "") -> str:
    """Sanitise the filled-in body and wrap it in a clean HTML document."""
    attributes = "".join(
        f' {name}="{html.escape(value, quote=True)}"' for name, value in document.body_attributes.items()
    )
    styles = "".join(f"<style>{css}</style>\n" for css in document.styles if css)
    return (
        "<!DOCTYPE html>\n<html>\n<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n{styles}</head>\n"
        f"<body{attributes}>\n{sanitize_fragment(inner_html)}\n</body>\n</html>"
    )


class _TextFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: List[str] = []

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def visible_text(fragment: str) -> str:
    finder = _TextFinder()
    finder.feed(sanitize_fragment(fragment))
    finder.close()
    return "".join(finder.text)


def sandboxed_preview(document_html: str, width: str = "100%", height: int = 640) -> str:
    """Wrap an email in an iframe that cannot run scripts or reach the app."""
    policy = "default-src 'none'; img-src https: http: data:; style-src 'unsafe-inline'; font-src https:"
    guarded = document_html.replace(
        "<head>", f'<head><meta http-equiv="Content-Security-Policy" content="{policy}">', 1
    )
    return (
        "<!DOCTYPE html><html><body style='margin:0;display:flex;justify-content:center;background:transparent'>"
        f'<iframe sandbox="" referrerpolicy="no-referrer" title="Email preview" '
        f'srcdoc="{html.escape(guarded, quote=True)}" '
        f"style='width:{width};max-width:100%;height:{height}px;border:1px solid #d5dbe3;"
        "border-radius:12px;background:#fff;box-sizing:border-box'></iframe></body></html>"
    )
