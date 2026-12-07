"""What a lead visibly lacks, and what to offer them for it (2026-11-25, owner: "if it is missing a website or looks as if
it needs services we provide, this is exactly what should be mentioned and shown").

Deterministic and evidence based, like ``qualify``: every need comes from something observed (no website on the map or
search listing, a website that would not open, the site's own markup and links). No model decides a need. Each need says
what was seen, what to offer for it, where it was seen, and whether it matches the service the user is selling."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import asdict, dataclass

from gambit.outreach.htmlparse import Page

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


# key -> (gap, offer, words in the user's service that make this need theirs to sell)
CATALOG: dict[str, tuple[str, str, str]] = {
    "no_website": ("No website of their own. Customers can only find a listing and a phone number.",
                   "A website that shows up on Google, with tap to call and a way to book or ask for a quote",
                   r"web|site|seo|google|online|receptionist|call|answer|book|lead|market"),
    "site_down": ("Their website would not open ({why}). Customers who look them up hit a dead end.",
                  "Fix or rebuild the website so customers can reach them",
                  r"web|site|seo|google|online|receptionist|call|answer|book|lead|market"),
    "not_secure": ("Their website is not secure (no https), so browsers warn visitors away.",
                   "Move the website to https", r"web|site|seo|google|online|secur"),
    "not_mobile": ("Their website is not built for phones.", "A phone friendly website", r"web|site|seo|google|online|mobile"),
    "no_booking": ("No way to book a job, an appointment or a quote online. Every booking needs a phone call.",
                   "Online booking, or an AI receptionist that answers calls and books jobs",
                   r"book|schedul|appointment|receptionist|call|answer|job|quote|lead"),
    "no_chat": ("No chat or text us on the website. Visitors after hours have no one to ask.",
                "Website chat and text replies that answer leads day and night",
                r"chat|text|sms|receptionist|answer|lead|message|call"),
    "no_contact_online": ("No email or contact form published. The only way in is a phone call.",
                          "A contact form and texting, so leads are not lost to voicemail",
                          r"form|lead|text|sms|chat|receptionist|answer|call|email"),
}


WEB_SERVICE_RE = re.compile(r"web|site|seo|google|online", re.I)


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
