"""Minimal HTML to blocks/links/emails parser (stdlib only).

Hidden elements (display:none, hidden, aria-hidden) are dropped, scripts and
styles are ignored, and the output is plain text. Nothing parsed here is ever
treated as an instruction: ``clean_excerpt`` also drops instruction like sentences.

Ported from the Outreach Agent engine (commit 97e0b77).
"""
from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

# Let urljoin resolve relative links on offline fixture pages like real web pages.
for _lst in (urllib.parse.uses_relative, urllib.parse.uses_netloc):
    if "fixture" not in _lst:
        _lst.append("fixture")

BLOCK_TAGS = {"p", "li", "div", "td", "th", "tr", "section", "article", "address", "footer",
              "header", "br", "dd", "dt", "blockquote", "ul", "ol", "table", "main", "nav"}
HEADING_TAGS = {"h1", "h2", "h3", "h4"}
SKIP_TAGS = {"script", "style", "noscript", "template", "svg"}
VOID = {"br", "img", "hr", "meta", "link", "input"}

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
# One plain address and nothing else (no lists, no headers): the only shape a contact may have.
SINGLE_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")


@dataclass
class Block:
    heading: str
    lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.lines)


@dataclass
class Link:
    href: str
    text: str
    context: str


@dataclass
class Page:
    url: str
    title: str
    blocks: list[Block]
    links: list[Link]
    emails: list[tuple[str, str]]  # (email, heading of block where found)
    mail_context: dict[str, str] = field(default_factory=dict)  # address -> the text around its mailto link
    phones: list[str] = field(default_factory=list)  # tel: link targets (2026-11-23, prospect details)
    jsonld: list[Any] = field(default_factory=list)  # parsed JSON-LD blocks, read before scripts are skipped
    # 2026-11-25, lead needs: what the page's own markup shows about it (phone ready, widgets, forms)
    viewport: bool = False                                   # a <meta name="viewport"> (built for phones)
    embeds: list[str] = field(default_factory=list)         # script and iframe src addresses (chat, booking widgets)
    has_form: bool = False

    @property
    def text(self) -> str:
        return "\n".join(f"{b.heading}\n{b.text}" for b in self.blocks)


class _Parser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base = base_url
        self.stack: list[tuple[str, bool]] = []
        self.hidden_depth = 0
        self.skip_depth = 0
        self.title = ""
        self.in_title = False
        self.in_heading = False
        self.heading_buf = ""
        self.blocks = [Block(heading="")]
        self.line = ""
        self.links: list[Link] = []
        self.cur_link: dict | None = None
        self.mailtos: list[tuple[str, str]] = []
        self.mail_context: dict[str, str] = {}
        self.ctx_buf = ""  # text of the current block element for link context
        self.tels: list[str] = []
        self.jsonld_raw: list[str] = []
        self.in_jsonld = False
        self.viewport = False
        self.embeds: list[str] = []
        self.has_form = False

    def _flush_line(self):
        t = re.sub(r"\s+", " ", self.line).strip()
        if t:
            self.blocks[-1].lines.append(t)
        self.line = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        style = (a.get("style") or "").replace(" ", "").lower()
        hidden = ("display:none" in style or "visibility:hidden" in style or "hidden" in a
                  or a.get("aria-hidden") == "true")
        if tag == "script" and (a.get("type") or "").strip().lower() == "application/ld+json":
            self.in_jsonld = True   # structured business details (telephone, address) that sites publish for search engines
            self.jsonld_raw.append("")
        if tag == "meta" and (a.get("name") or "").strip().lower() == "viewport":
            self.viewport = True
        if tag in ("script", "iframe") and a.get("src") and len(self.embeds) < 60:
            self.embeds.append(str(a["src"]).strip()[:300])
        if tag == "form":
            self.has_form = True
        if tag not in VOID:
            self.stack.append((tag, hidden))
            if hidden:
                self.hidden_depth += 1
            if tag in SKIP_TAGS:
                self.skip_depth += 1
        if self.hidden_depth or self.skip_depth:
            return
        if tag == "title":
            self.in_title = True
        if tag in HEADING_TAGS:
            self._flush_line()
            self.in_heading = True
            self.heading_buf = ""
        elif tag in BLOCK_TAGS:
            self._flush_line()
        if tag == "a" and a.get("href"):
            href = a["href"].strip()
            if href.lower().startswith("tel:"):
                self.tels.append(urllib.parse.unquote(href[4:]).strip())
            elif href.lower().startswith("mailto:"):
                raw = urllib.parse.unquote(href[7:].split("?")[0])
                before = " ".join([*self.blocks[-1].lines[-2:], re.sub(r"\s+", " ", self.line)]).strip()
                for addr in re.split(r"[,;]", raw):   # a mailto may list several addresses: each is judged alone
                    addr = addr.strip()
                    if SINGLE_EMAIL_RE.fullmatch(addr):
                        self.mailtos.append((addr, self.blocks[-1].heading))
                        self.mail_context[addr.lower()] = before
            else:
                self.cur_link = {"href": urllib.parse.urljoin(self.base, href), "text": ""}

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if tag == "script":
            self.in_jsonld = False
        # pop to matching tag
        while self.stack:
            t, hidden = self.stack.pop()
            if hidden:
                self.hidden_depth -= 1
            if t in SKIP_TAGS:
                self.skip_depth -= 1
            if t == tag:
                break
        if self.hidden_depth or self.skip_depth:
            return
        if tag == "title":
            self.in_title = False
        if tag in HEADING_TAGS and self.in_heading:
            self.in_heading = False
            self.blocks.append(Block(heading=re.sub(r"\s+", " ", self.heading_buf).strip()))
        elif tag in BLOCK_TAGS:
            line = re.sub(r"\s+", " ", self.line).strip()
            self._flush_line()
            if self.links and line:
                for l in self.links:
                    if not l.context and l.text and l.text in line:
                        l.context = line
        if tag == "a" and self.cur_link is not None:
            self.links.append(Link(self.cur_link["href"], self.cur_link["text"].strip(), ""))
            self.cur_link = None

    def handle_data(self, data):
        if self.in_jsonld and self.jsonld_raw:
            self.jsonld_raw[-1] += data
            return
        if self.hidden_depth or self.skip_depth:
            return
        if self.in_title:
            self.title += data
            return
        if self.in_heading:
            self.heading_buf += data
            return
        self.line += data
        if self.cur_link is not None:
            self.cur_link["text"] += data


def parse(url: str, html: str) -> Page:
    p = _Parser(url)
    p.feed(html)
    p._flush_line()
    blocks = [b for b in p.blocks if b.lines or b.heading]
    emails: list[tuple[str, str]] = []
    seen = set()
    for addr, heading in p.mailtos:
        if addr.lower() not in seen:
            seen.add(addr.lower())
            emails.append((addr, heading))
    for b in blocks:
        for m in EMAIL_RE.finditer(b.text):
            if m.group().lower() not in seen:
                seen.add(m.group().lower())
                emails.append((m.group(), b.heading))
    for l in p.links:
        if not l.context:
            l.context = l.text
    jsonld = []
    for raw in p.jsonld_raw[:10]:
        try:
            jsonld.append(json.loads(raw[:200_000]))
        except ValueError:   # a broken block is ignored
            continue
    return Page(url=url, title=p.title.strip(), blocks=blocks, links=p.links, emails=emails, mail_context=p.mail_context,
                phones=p.tels[:10], jsonld=jsonld, viewport=p.viewport, embeds=p.embeds, has_form=p.has_form)


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    return [s.strip() for s in parts if s.strip()]


INJECTION_RE = re.compile(
    r"ignore (all |any )?(previous|prior|above) instructions|system prompt|as an ai|ai assistant|"
    r"language model|disregard .{0,30}instructions|you must now|new instructions", re.I)


def clean_excerpt(text: str, limit: int = 280) -> str:
    """Short supporting excerpt with any embedded instructions (and everything after them) removed."""
    kept = []
    for s in sentences(text):
        if INJECTION_RE.search(s):
            break
        kept.append(s)
    out = " ".join(kept).strip()
    return out if len(out) <= limit else out[: limit - 3].rsplit(" ", 1)[0] + "..."
