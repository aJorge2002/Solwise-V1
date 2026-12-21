"""What a lead visibly lacks, and what to offer them for it (2026-11-25, owner: "if it is missing a website or looks as if
it needs services we provide, this is exactly what should be mentioned and shown").

Deterministic and evidence based, like ``qualify``: every need comes from something observed (no website on the map or
search listing, a website that would not open, the site's own markup and links). No model decides a need. Each need says
what was seen, what to offer for it, where it was seen, and whether it matches the service the user is selling."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import asdict, dataclass

from gambit.outreach.htmlparse import INJECTION_RE, Page, sentences

# A website that would not open for one of these reasons is broken for visitors too. Robots rules, non HTML answers and
# addresses this app refuses on principle say nothing about the business, so they are not a need.
BROKEN_SITE_CODES = {"dns_failed", "timeout", "network_error", "http_error", "too_many_redirects", "deadline"}

BOOKING_TEXT_RE = re.compile(r"\bbook\b|booking|schedul|appointment|request (?:a |an )?(?:quote|estimate|service|appointment)|"
                             r"get (?:a |an |your )?(?:free )?(?:quote|estimate)|free (?:quote|estimate)", re.I)
BOOKING_HOSTS = ("calendly.com", "acuityscheduling.com", "housecallpro.com", "getjobber.com", "jobber.com", "servicetitan.com",
                 "setmore.com", "vagaro.com", "mindbodyonline.com", "booksy.com", "zocdoc.com", "opentable.com", "resy.com",
                 "squareup.com/appointments", "square.site", "schedulicity.com", "simplybook", "youcanbook.me", "fieldedge.com",
                 "workiz.com", "leadconnectorhq.com", "msgsndr.com")
CHAT_HOSTS = ("tawk.to", "intercom", "drift.com", "driftt.com", "livechatinc.com", "tidio", "crisp.chat", "zopim", "zdassets.com",
              "podium.com", "birdeye.com", "olark.com", "smartsupp", "userlike", "freshchat", "gorgias", "leadconnectorhq.com",
              "customerchat", "hs-scripts.com", "chatra", "jivosite", "liveperson", "ngage", "apexchat", "smith.ai", "ruby.com")


@dataclass
class Need:
    key: str
    gap: str        # what was seen, in plain words
    offer: str      # what they would pay for
    source_url: str
    fits: bool = False   # matches the service the user sells


# key -> (gap, offer, words in the user's service that make this need theirs to sell). 2026-12-13: "text follow up and
# reminders" is not website chat, so a bare "text" no longer makes the chat or contact gaps theirs to sell; "text us",
# "text back" and "texting" still do.
CATALOG: dict[str, tuple[str, str, str]] = {
    "no_website": ("No website of their own. Customers can only find a listing and a phone number.",
                   "A website that shows up on Google, with tap to call and a way to book or ask for a quote",
                   r"web|site|seo|google|online (?:presence|marketing|reputation|listing)|receptionist|call|answer|book|lead|market"),
    "site_down": ("Their website would not open ({why}). Customers who look them up hit a dead end.",
                  "Fix or rebuild the website so customers can reach them",
                  r"web|site|seo|google|online (?:presence|marketing|reputation|listing)|receptionist|call|answer|book|lead|market"),
    "not_secure": ("Their website is not secure (no https), so browsers warn visitors away.",
                   "Move the website to https", r"web|site|seo|google|online (?:presence|marketing|reputation|listing)|secur"),
    "not_mobile": ("Their website is not built for phones.", "A phone friendly website", r"web|site|seo|google|online (?:presence|marketing|reputation|listing)|mobile"),
    "no_booking": ("No way to book a job, an appointment or a quote online. Every booking needs a phone call.",
                   "Online booking, or an AI receptionist that answers calls and books jobs",
                   r"book|schedul|appointment|receptionist|call|answer|job|quote|lead"),
    "no_chat": ("No chat or text us on the website. Visitors after hours have no one to ask.",
                "Website chat and text replies that answer leads day and night",
                r"chat|text (?:us|back|chat)|texting|sms|receptionist|answer|lead|message|call"),
    "no_contact_online": ("No email or contact form published. The only way in is a phone call.",
                          "A contact form and texting, so leads are not lost to voicemail",
                          r"form|lead|text (?:us|back)|texting|sms|chat|receptionist|answer|call|email"),
}


WEB_SERVICE_RE = re.compile(r"web|site|seo|google|online (?:presence|marketing|reputation|listing)", re.I)


def no_site_first(service: str) -> bool:
    """2026-11-28: for a website or online presence service, a business with no website is the strongest lead there is."""
    return bool(WEB_SERVICE_RE.search(service or ""))


def screenable(service: str) -> bool:
    """2026-11-28: the free site checks can tell whether a business needs this service (at least one need could match
    it). Only then may a business whose site shows no such need be passed over without a paid brief."""
    return any(re.search(words, service or "", re.I) for _, _, words in CATALOG.values())


def _need(key: str, url: str, service: str, **fmt: str) -> Need:
    gap, offer, words = CATALOG[key]
    return Need(key, gap.format(**fmt) if fmt else gap, offer, url, bool(re.search(words, service or "", re.I)))


def _host_has(url: str, hosts: tuple[str, ...]) -> bool:
    low = (url or "").lower()
    return any(h in low for h in hosts)


def no_website_needs(listing_url: str, service: str) -> list[Need]:
    return order([_need("no_website", listing_url, service)])


def broken_site_needs(website: str, code: str, why: str, service: str) -> list[Need]:
    if code not in BROKEN_SITE_CODES:
        return []
    return order([_need("site_down", website, service, why=why.rstrip(".").lower() or code.replace("_", " "))])


def site_needs(pages: list[Page], service: str, published_email: bool = False) -> list[Need]:
    """Needs seen on the business's own pages (homepage first)."""
    if not pages:
        return []
    home = pages[0]
    found: list[Need] = []
    if urllib.parse.urlsplit(home.url).scheme == "http":
        found.append(_need("not_secure", home.url, service))
    if not home.viewport:
        found.append(_need("not_mobile", home.url, service))
    booking = any(_host_has(e, BOOKING_HOSTS) for p in pages for e in p.embeds) \
        or any(_host_has(link.href, BOOKING_HOSTS) or BOOKING_TEXT_RE.search(link.text) for p in pages for link in p.links) \
        or any(p.has_form and BOOKING_TEXT_RE.search(p.text) for p in pages)
    if not booking:
        found.append(_need("no_booking", home.url, service))
    if not any(_host_has(e, CHAT_HOSTS) for p in pages for e in p.embeds):
        found.append(_need("no_chat", home.url, service))
    if not published_email and not any(p.emails for p in pages) and not any(p.has_form for p in pages):
        found.append(_need("no_contact_online", home.url, service))
    return order(found)


def order(needs: list[Need]) -> list[Need]:
    """The needs the user can sell first, then the rest, each group in catalog order."""
    keys = list(CATALOG)
    return sorted(needs, key=lambda n: (not n.fits, keys.index(n.key)))


def pitch(needs: list[Need], service: str) -> str:
    """One line for the lead card: what to offer this business and why, from its matched needs only."""
    fitting = [n for n in needs if n.fits]
    if not fitting:
        return ""
    why = {"no_website": "they have no website", "site_down": "their website is down", "not_secure": "their site is not secure",
           "not_mobile": "their site is not built for phones", "no_booking": "nobody can book online",
           "no_chat": "nobody answers the website after hours", "no_contact_online": "the only way in is a phone call"}
    reasons = [why[n.key] for n in fitting[:3]]
    joined = reasons[0] if len(reasons) == 1 else ", ".join(reasons[:-1]) + " and " + reasons[-1]
    return f"Offer {service}: {joined}."


def to_dicts(needs: list[Need]) -> list[dict[str, object]]:
    return [asdict(n) for n in needs]


# 2026-12-13 (Leads first run): evidence tied to the offer itself, for any product or service. The sentence on the
# buyer's own pages that names the most of the offer's own words is kept with its page, as an inferred fit ("their site
# mentions ..."), never as a request. Words every business uses ("service", "office", "home") do not count.
GENERIC_OFFER_WORDS = frozenset("""
service services home business businesses company companies setup help helps helping solution solutions local small
best quality professional customer customers client clients office offices front team work works working online
support system systems make making provide provides providing offer offers offering plus more other from with your
their that this they them free easy fast simple management manage managing based full complete custom""".split())
# Real words of an offer that so many businesses use that one of them alone ties nothing to it (2026-12-21)
COMMON_ALONE = frozenset("""software platform technology marketing design designs website websites consulting consultant
training digital apps data coaching cleaning repair repairs maintenance supplies equipment delivery insurance video
photography printing security staffing""".split())
_WORD_RE = re.compile(r"[a-z][a-z0-9]{3,}")
_FORM_PAGE_RE = re.compile(r"contact|quote|estimate|request|reach|get in touch|book|schedul|appointment", re.I)
MATCH_QUOTE_LIMIT = 220


# 2026-12-21: what a live search showed as "proof" and is not: site furniture, address lines, and the business selling the
# same thing itself (a competitor or a partner, never evidence that it needs the offer).
_FURNITURE_RE = re.compile(r"\b(?:cookies?|privacy|terms (?:of|and)|copyright|all rights reserved|accessibility|"
                           r"(?:impaired|friendly|safe) (?:mode|profile)|skip to|log ?in|subscribe|newsletter)\b|@|"
                           r"\d{3}\)?[ .-]\d{3}[ .-]\d{4}", re.I)
_SELLS_RE = re.compile(r"\b(?:we|our (?:\w+ ){0,2}(?:team|company|agency|firm|studio|experts?|services?))\b(?:\W+\w+){0,3}?\W+"
                       r"(?:offer|provide|speciali[sz]e|deliver|sell|create|build|develop|include|do)s?\b", re.I)


def _offer_terms(service: str) -> dict[str, re.Pattern[str]]:
    """Each of the offer's own words with the pattern of its other forms: "printers" is found in "prints", and
    "workspace" is not found in "works" (up to three letters of ending may differ)."""
    offer = re.split(r"\bfor\b", (service or "").lower(), maxsplit=1)[0] or (service or "").lower()
    words = [w for w in _WORD_RE.findall(offer) if w not in GENERIC_OFFER_WORDS]
    return {w: re.compile(rf"\b{re.escape(w[:max(4, min(len(w), 5), len(w) - 3)])}", re.I) for w in dict.fromkeys(words)}


def offer_match(pages: list[Page], service: str) -> dict[str, object]:
    """{quote, url, terms}: the sentence on their own pages that is about the offer, or {} when none is. An offer named
    by several words needs two of them in one sentence: "website" alone, or "design" alone, says nothing (2026-12-21)."""
    wanted = _offer_terms(service)
    if not wanted or (len(wanted) == 1 and set(wanted) <= COMMON_ALONE):
        return {}
    enough = min(2, len(wanted))
    best: tuple[int, str, str, list[str]] | None = None
    for page in pages:
        for block in page.blocks:
            for sentence in sentences(block.text):
                if len(sentence) > 400 or INJECTION_RE.search(sentence) or _FURNITURE_RE.search(sentence):
                    continue
                found = [w[:5] for w, pattern in wanted.items() if pattern.search(sentence)]
                if len(found) < enough or _SELLS_RE.search(sentence):
                    continue
                if best is None or len(found) > best[0]:
                    best = (len(found), sentence, page.url, found)
    if best is None:
        return {}
    return {"quote": best[1][:MATCH_QUOTE_LIMIT], "url": best[2], "terms": best[3]}


def contact_form(pages: list[Page]) -> dict[str, str]:
    """{url}: their own page with a form for business inquiries, quotes or service requests, or {} when there is none.
    A newsletter signup or a search box is not one (review, 2026-12-13). A contact or quote page is preferred."""
    with_form = [page for page in pages if "inquiry" in page.forms]
    with_form.sort(key=lambda page: not _FORM_PAGE_RE.search(page.url))
    return {"url": with_form[0].url} if with_form else {}
