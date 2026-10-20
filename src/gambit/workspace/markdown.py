"""A small, safe Markdown renderer for assistant replies (2026-10-20). Pure.

Everything is HTML-escaped first; only then are a few patterns turned into tags: paragraphs, line breaks, bullet and numbered
lists, **bold**, *italic*, `code` and short headings (shown as bold lines). No links, images, raw HTML or attributes are ever
produced, so text from a model or a file cannot add markup or scripts to the page."""

from __future__ import annotations

import html
import re

from markupsafe import Markup

_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_ITALIC = re.compile(r"(?<![*\w])\*(?=\S)([^*]+?)(?<=\S)\*(?![*\w])")
_CODE = re.compile(r"`([^`]{1,200})`")
_BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
_NUMBER = re.compile(r"^\s*\d{1,2}[.)]\s+(.*)$")
_HEADING = re.compile(r"^\s*#{1,6}\s+(.*)$")
_URL = re.compile(r"\bhttps?://\S+|\bwww\.\S+", re.I)
MAX_CHARS = 6000


def _inline(text: str) -> str:
    out = html.escape(text, quote=True)
    out = _CODE.sub(lambda m: f"<code>{m.group(1)}</code>", out)
    out = _BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", out)
    out = _ITALIC.sub(lambda m: f"<em>{m.group(1)}</em>", out)
    return out


def strip_links(text: str) -> str:
    return _URL.sub("[link removed]", text)


def render(text: object) -> Markup:
    source = strip_links(str(text or "")[:MAX_CHARS]).replace("\r\n", "\n")
    blocks: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    kind = ""

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append("<p>" + "<br>".join(_inline(line) for line in paragraph) + "</p>")
            paragraph.clear()

    def flush_list() -> None:
        nonlocal kind
        if items:
            blocks.append(f"<{kind}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{kind}>")
            items.clear()
        kind = ""

    for line in source.split("\n"):
        if not line.strip():
            flush_paragraph()
            flush_list()
            continue
        bullet, number, heading = _BULLET.match(line), _NUMBER.match(line), _HEADING.match(line)
        if bullet or number:
            flush_paragraph()
            wanted = "ul" if bullet else "ol"
            if kind and kind != wanted:
                flush_list()
            kind = wanted
            items.append((bullet or number).group(1))
        elif heading:
            flush_paragraph()
            flush_list()
            blocks.append(f"<p class=\"md-h\"><strong>{_inline(heading.group(1))}</strong></p>")
        else:
            flush_list()
            paragraph.append(line.strip())
    flush_paragraph()
    flush_list()
    return Markup("".join(blocks))
