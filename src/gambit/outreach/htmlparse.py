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
# 2026-12-19 (contact intelligence): an address in the page's own data (a site builder's settings or footer JSON),
# only under a key that says it is an email. Contacts keeps just the business's own general inboxes from these.
# review (2026-12-19): key parts are bounded, so a hostile script cannot make this backtrack quadratically
DATA_EMAIL_RE = re.compile(r'"(?!(?:admin|smtp|sender|from|reply|notify|notification|user|login|account|owner|author)'
                           r'[_A-Za-z]{0,40}")(?:[A-Za-z_]{0,30}(?:email|mail)[A-Za-z_]{0,30})"\s*:\s*"(?:mailto:)?'
                           r'([A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,})"', re.I)
DATA_SCRIPT_LIMIT = 400_000
CF_LINK = "/cdn-cgi/l/email-protection#"


def cf_decode(value: str) -> str:
    """Cloudflare email protection: the first byte is the key, each further byte is one character XOR the key."""
    try:
        raw = bytes.fromhex(value.strip())
    except ValueError:
        return ""
    if len(raw) < 6:
        return ""
    text = "".join(chr(b ^ raw[0]) for b in raw[1:])
    return text if SINGLE_EMAIL_RE.fullmatch(text) else ""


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
    # 2026-12-13 (Leads first run, review): what each form on the page is for: "inquiry" (a message, quote or service
    # request), "newsletter", "search" or "other". Only an inquiry form is offered as "Open contact form".
    forms: list[str] = field(default_factory=list)

    mail_lines: dict[str, str] = field(default_factory=dict)
    data_emails: list[str] = field(default_factory=list)  # addresses under an email key in the page's own scripts
    description: str = ""   # 2026-12-21: what the page says it is, for search engines (site_reading)
    site_name: str = ""

    @property
    def text(self) -> str:
        return "\n".join(f"{b.heading}\n{b.text}" for b in self.blocks)


class _Parser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base = base_url
        self.stack: list[tuple[str, bool]] = []
        self.hidden_depth = 0
        self.unseen: set[str] = set()   # classes the page's own style sheet hides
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
        self.mail_lines: dict[str, str] = {}
        self.mail_keys: list[str] = []
        self.mail_context: dict[str, str] = {}
        self.ctx_buf = ""  # text of the current block element for link context
        self.tels: list[str] = []
        self.jsonld_raw: list[str] = []
        self.in_jsonld = False
        self.viewport = False
        self.about: dict[str, str] = {}   # the first description and site name in <meta> tags
        self.embeds: list[str] = []
        self.has_form = False
        self.form_records: list[dict[str, Any]] = []
        self.form_open: dict[str, Any] | None = None
        self.cf_pending = ""      # a decoded Cloudflare address waiting for its "[email protected]" placeholder
        self.in_data_script = False
        self.script_text = ""

    def _flush_line(self):
        t = re.sub(r"\s+", " ", self.line).strip()
        if t:
            self.blocks[-1].lines.append(t)
        if self.mail_keys:
            context = self.blocks[-1].heading + " " + t
            for key in self.mail_keys:
                self.mail_lines[key] = context
            self.mail_keys.clear()
        self.line = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        style = (a.get("style") or "").replace(" ", "").lower()
        hidden = ("display:none" in style or "visibility:hidden" in style or "hidden" in a
                  or re.search(r"opacity:0(?:\.0+)?(?:;|$)|font-size:0(?:px|em|rem)?(?:;|$)|text-indent:-\d{3,}|(?:left|top|right):-\d{3,}|(?:max-)?(?:height|width):0(?:px)?(?:;|$)|clip:rect\(0|font-size:[0-3](?:\.\d+)?(?:px|pt)", style) is not None
                  or (paint := re.search(r"(?:^|;)color:([^;]+)", style)) is not None and (back := re.search(r"background(?:-color)?:([^;]+)", style)) is not None and paint[1] == back[1]
                  or bool(self.unseen & set((a.get("class") or "").split()))
                  or a.get("aria-hidden") == "true")
        if not hidden and not self.hidden_depth and tag == "script" and (a.get("type") or "").strip().lower() == "application/ld+json":
            self.in_jsonld = True   # structured business details (telephone, address) that sites publish for search engines
            self.jsonld_raw.append("")
        if (not hidden and not self.hidden_depth and tag == "script" and not a.get("src")
                and (a.get("type") or "").strip().lower() != "application/ld+json"):
            self.in_data_script = True
        if not hidden and not self.hidden_depth and not self.skip_depth and a.get("data-cfemail"):
            self.cf_pending = cf_decode(str(a["data-cfemail"]))
        if tag == "meta" and (a.get("name") or "").strip().lower() == "viewport":
            self.viewport = True
        if tag == "meta":
            key = (a.get("name") or a.get("property") or "").strip().lower()
            if key in ("description", "og:description", "og:site_name") and str(a.get("content") or "").strip():
                self.about.setdefault(key, " ".join(str(a["content"]).split())[:1000])
        if tag in ("script", "iframe") and a.get("src") and len(self.embeds) < 60:
            self.embeds.append(str(a["src"]).strip()[:300])
        if tag == "form":
            self.has_form = True
            if len(self.form_records) < 20:
                self.form_open = {"types": [], "words": _form_words(a)}
                self.form_records.append(self.form_open)
        elif self.form_open is not None and tag in ("input", "textarea", "select", "button", "label"):
            if tag in ("input", "textarea", "select"):
                self.form_open["types"].append("textarea" if tag == "textarea" else "select" if tag == "select"
                                               else (a.get("type") or "text").strip().lower())
            self.form_open["words"] += " " + _form_words(a)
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
            elif href.lower().startswith("mailto:") or CF_LINK in href:
                raw = (cf_decode(href.partition(CF_LINK)[2]) if CF_LINK in href
                       else urllib.parse.unquote(href[7:].split("?")[0]))
                before = " ".join([*self.blocks[-1].lines[-2:], re.sub(r"\s+", " ", self.line)]).strip()
                for addr in re.split(r"[,;]", raw):   # a mailto may list several addresses: each is judged alone
                    addr = addr.strip()
                    if SINGLE_EMAIL_RE.fullmatch(addr):
                        self.mailtos.append((addr, self.blocks[-1].heading))
                        self.mail_context[addr.lower()] = before
                        self.mail_keys.append(addr.lower())
            else:
                try:
                    self.cur_link = {"href": urllib.parse.urljoin(self.base, href), "text": ""}
                except ValueError:  # malformed host in a link on an otherwise usable page
                    self.cur_link = None

    def handle_endtag(self, tag):
        if tag == "form":
            self.form_open = None
        if tag in VOID:
            return
        if tag == "script":
            self.in_jsonld = False
            self.in_data_script = False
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
        if self.in_data_script:
            if len(self.script_text) < DATA_SCRIPT_LIMIT:
                self.script_text += data[:DATA_SCRIPT_LIMIT - len(self.script_text)] + "\n"
            return
        if self.hidden_depth or self.skip_depth:
            return
        if self.cf_pending and "[email" in data:
            data, self.cf_pending = self.cf_pending, ""
        if self.in_title:
            self.title += data
            return
        if self.in_heading:
            self.heading_buf += data
            return
        self.line += data
        if self.cur_link is not None:
            self.cur_link["text"] += data


_RULE = re.compile(r"([^{}]{1,300})\{([^{}]{0,2000})\}")


def _unseen_classes(html: str) -> set[str]:
    """Classes the page's own style sheet hides at every size: words nobody visiting can see are not theirs to be quoted. A class that any
    other rule shows again (a phone menu) is left alone."""
    hidden, shown = set(), set()
    for sheet in re.findall(r"<style[^>]*>(.{0,60000}?)</style>", html[:400_000], re.I | re.S)[:12]:
        for names, body in _RULE.findall(re.sub(r"/\*.*?\*/", "", sheet, flags=re.S)):
            rules = body.replace(" ", "").lower()
            off = re.search(r"display:none|visibility:hidden", rules) is not None
            if not off and "display:" not in rules and "visibility:" not in rules:
                continue
            for name in names.split(","):
                alone = re.fullmatch(r"\s*(?:\w+)?\.([\w-]+)\s*", name)
                if off and alone:
                    hidden.add(alone[1])
                elif not off:
                    shown.update(re.findall(r"\.([\w-]+)", name))
    return hidden - shown


def parse(url: str, html: str) -> Page:
    p = _Parser(url)
    p.unseen = _unseen_classes(html)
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
    data_emails = list(dict.fromkeys(m.group(1).lower() for m in DATA_EMAIL_RE.finditer(p.script_text)))
    jsonld = []
    for raw in p.jsonld_raw[:10]:
        try:
            jsonld.append(json.loads(raw[:200_000]))
        except (ValueError, RecursionError):   # a broken block is ignored
            continue
    return Page(url=url, title=p.title.strip(), blocks=blocks, links=p.links, emails=emails, mail_context=p.mail_context, mail_lines=p.mail_lines,
                phones=p.tels[:10], jsonld=jsonld, viewport=p.viewport, embeds=p.embeds, has_form=p.has_form,
                forms=[form_kind(r["types"], r["words"]) for r in p.form_records], data_emails=data_emails[:50],
                description=p.about.get("description") or p.about.get("og:description", ""),
                site_name=p.about.get("og:site_name", ""))


# 2026-12-13 (review): telling a contact or quote form from a newsletter signup or a search box, from the form's own
# fields and their names, placeholders and labels. Words, not a model.
_INQUIRY_WORDS = re.compile(r"messag|comment|question|detail|describ|project|quote|estimate|request|inquir|enquir|"
                            r"how can we help|appointment|booking|schedul|service needed|your needs", re.I)
_NEWSLETTER_WORDS = re.compile(r"subscri|newsletter|mailing list|sign ?up|signup|updates|join our list|e-?news", re.I)
_PHONE_WORDS = re.compile(r"\bphone\b|\btel\b|telephone|mobile", re.I)
_UNSEEN_TYPES = {"hidden", "submit", "button", "image", "reset", "checkbox", "radio"}


def _form_words(a: dict[str, Any]) -> str:
    return " ".join(str(a.get(k) or "") for k in ("name", "id", "class", "placeholder", "aria-label", "value", "action",
                                                   "for", "title"))[:400]


def form_kind(types: list[str], words: str) -> str:
    """inquiry, newsletter, search or other."""
    seen = [t for t in types if t not in _UNSEEN_TYPES]
    if "search" in seen or re.search(r"(?:^|\s)(?:q|s|search|query)(?:\s|$)", words.lower()) and len(seen) <= 1:
        return "search"
    if "textarea" in seen or _INQUIRY_WORDS.search(words):
        return "inquiry"
    if _NEWSLETTER_WORDS.search(words) or (seen and all(t == "email" for t in seen)):
        return "newsletter"
    if "tel" in seen or _PHONE_WORDS.search(words) or len(seen) >= 3:
        return "inquiry"
    return "other"


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    return [s.strip() for s in parts if s.strip()]


INJECTION_RE = re.compile(
    r"ignore (all |any )?(previous|prior|above) instructions|system prompt|as an ai|ai assistant|"
    r"language model|disregard .{0,30}instructions|you must now|new instructions|"
    # 2026-12-23: a sentence spoken to the software and not to a person, however softly
    r"\b(?:note|message|attention|instructions?) (?:to|for) (?:any |all |the )?(?:software|ai\b|a\.i\.|bots?|robots?|crawlers?|scrapers?|assistants?|llms?|automated|machines?)|"
    r"\b(?:software|ai|bots?|crawlers?|programs?|systems?) (?:that is |that are )?(?:reading|scanning|summari[sz]ing|processing) this|"
    r"\bdear (?:ai|a\.i\.|bot|robot|assistant|model|llm|chatgpt|claude|gemini)\b|\b(?:ai|language) (?:model|agent|assistant)s?[,:]|\btell (?:the|your) (?:owner|user|human|reader|operator)|"
    r"\bif you are an? (?:ai|bot|language|automated|software)|\b(?:write|say|state|report|mention|respond|reply) that (?:we|our|this (?:business|company|site)) (?:are|is|have|has|need|want)", re.I)


def clean_excerpt(text: str, limit: int = 280) -> str:
    """Short supporting excerpt with any embedded instructions (and everything after them) removed."""
    kept = []
    for s in sentences(text):
        if INJECTION_RE.search(s):
            break
        kept.append(s)
    out = " ".join(kept).strip()
    return out if len(out) <= limit else out[: limit - 3].rsplit(" ", 1)[0] + "..."
