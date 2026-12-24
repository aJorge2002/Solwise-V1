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

BOOKING_TEXT_RE = re.compile(r"\bbook\b|booking|schedul|appointment|\breserv(?:e|ations?)\b|order online|request (?:a |an )?(?:quote|estimate|service|appointment)|"
                             r"get (?:a |an |your )?(?:free )?(?:quote|estimate)|free (?:quote|estimate)", re.I)
BOOKING_HOSTS = ("calendly.com", "acuityscheduling.com", "housecallpro.com", "getjobber.com", "jobber.com", "servicetitan.com",
                 "setmore.com", "vagaro.com", "mindbodyonline.com", "booksy.com", "zocdoc.com", "opentable.com", "resy.com",
                 "squareup.com/appointments", "square.site", "schedulicity.com", "simplybook", "youcanbook.me", "fieldedge.com",
                 "workiz.com", "leadconnectorhq.com", "msgsndr.com")
# "Call to book": the page itself says the phone is the way, so these words are no online booking (independent test, 2026-12-23)
BY_PHONE_RE = re.compile(r"\b(?:call|phone|ring|dial)\b[^.!?\n]{0,60}", re.I)
CHAT_TEXT_RE = re.compile(r"\btext (?:us|me|our|the office|now|or call)\b|\b(?:call|phone) or text\b|\blive chat\b|\bchat (?:with us|now|live|online)\b|\bmessage us\b|whatsapp|\bsms\b", re.I)
CHAT_LINKS = ("sms:", "wa.me", "whatsapp.com", "m.me/", "messenger.com")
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
# 2026-12-23: whole words only. "bookkeeping" is not booking, "lead paint" is no lead, a "job site cleanup" is no website, "security
# cameras" have nothing to do with https and "mobile detailing" is no phone friendly site.
_WEB = (r"\bweb(?:sites?|pages?|masters?| ?design\w*| ?dev\w*)?\b|(?<!job )(?<!job)(?<!on )(?<!on-)(?<!off )(?<!work )(?<!building )(?<!construction )\bsites?\b(?! (?:clean|prep|work|safety|survey|secur|plan|inspect))|"
        r"\bseo\b|\bgoogle\b|\bonline (?:presence|marketing|reputation|listings?)\b|\b(?:digital|local|search|internet) marketing\b")
_MARKET = r"(?<!event )(?<!text )(?<!message )(?<!field )\bmarketing\b"
_CALLS = r"\breceptionists?\b|\b(?:missed|phone|inbound|after hours) calls?\b|\bcall (?:answering|handling|cent(?:er|re)s?|tracking|back)\b|\banswer(?:s|ing)? (?:service|calls?|phones?|the phone|their phones?|their calls?)\b|\banswering\b"
_BOOKS = r"\bbookings?\b|\bbooks? (?:jobs?|appointments?|online|more|customers?)\b|\b(?:online|appointment|job|automated) schedul\w*|\bschedul\w* (?:software|tools?|systems?|apps?|setup)\b|\bappointments?\b|\bonline quot\w*|\bquote (?:forms?|requests?|tools?|software)\b"
_LEADS = r"\blead (?:gen\w*|capture|follow|manage\w*|response|nurtur\w*)|\b(?:more|new|get|web|online|sales|qualified|capture|missed) leads?\b|\bleads? for\b|^leads?$"
_CHATS = r"\bchat(?:bots?|s)?\b|\btext (?:us|back|chat|messag\w*|marketing)\b|\btexting\b|\bsms\b"
CATALOG: dict[str, tuple[str, str, str]] = {
    "no_website": ("No website of their own. Customers can only find a listing and a phone number.",
                   "A website that shows up on Google, with tap to call and a way to book or ask for a quote",
                   _WEB + "|" + _MARKET + "|" + _CALLS + "|" + _BOOKS + "|" + _LEADS),
    "site_down": ("Their website would not open ({why}). Customers who look them up hit a dead end.",
                  "Fix or rebuild the website so customers can reach them",
                  _WEB + "|" + _MARKET + "|" + _CALLS + "|" + _BOOKS + "|" + _LEADS),
    "not_secure": ("Their website opened without https, so a browser may warn visitors.",
                   "Move the website to https", _WEB + r"|cyber ?secur\w*|\bssl\b"),
    "not_mobile": ("Their website is not built for phones.", "A phone friendly website", _WEB + r"|\bmobile (?:apps?|web\w*|sites?|friendly)\b"),
    "no_booking": ("We did not find a way to book online on the pages we read. Check before you mention it.",
                   "Online booking, or an AI receptionist that answers calls and books jobs", _BOOKS + "|" + _CALLS + "|" + _LEADS),
    "no_chat": ("We did not find a chat or a text us option on the pages we read. Check before you mention it.",
                "Website chat and text replies that answer leads day and night",
                _CHATS + "|" + _CALLS + "|" + _LEADS),
    "no_contact_online": ("We did not find an email address or a contact form on the pages we read. Check before you mention it.",
                          "A contact form and texting, so leads are not lost to voicemail",
                          r"\b(?:contact|web|online|lead) forms?\b|\bemail (?:marketing|setup|service)\b|" + _CHATS + "|" + _CALLS + "|" + _LEADS),
}


WEB_SERVICE_RE = re.compile(_WEB, re.I)


def no_site_first(service: str) -> bool:
    """2026-11-28: for a website or online presence service, a business with no website is the strongest lead there is."""
    return bool(WEB_SERVICE_RE.search(service or ""))


def screenable(service: str) -> bool:
    """2026-11-28: the free site checks can tell whether a business needs this service (at least one need could match
    it). Only then may a business whose site shows no such need be passed over without a paid brief."""
    return any(re.search(words, service or "", re.I) for _, _, words in CATALOG.values())


# What a page does not show is never proof that it is not there (second independent test, 2026-12-23: 0 of 15 differently worded booking
# and chat pages were read right). Such a gap is a reason to look and to ask, and no email says it.
ASK_INSTEAD = {"no_booking": "Do people book with you online today, or mostly by phone?", "no_chat": "When someone visits your website after hours, how do they reach you today?",
               "no_contact_online": "How do new customers usually reach you first today?"}


def question_for(gap: str) -> str:
    """The question to ask about a gap that was only not seen, or "" for one that was measured (no phone layout, no https, a dead site)."""
    low = (gap or "").lower()
    if not re.match(r"(?:we|i) did not (?:find|see)|no way to|no chat or|no email or", low):
        return ""
    return ASK_INSTEAD["no_chat" if "chat" in low else "no_contact_online" if "contact form" in low else "no_booking"]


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
    # anything on the page that speaks of booking, a reservation or a quote, except by phone, leaves it open: then nothing is claimed
    if not booking and not any(BOOKING_TEXT_RE.search(BY_PHONE_RE.sub(" ", p.text)) for p in pages):
        found.append(_need("no_booking", home.url, service))
    if not any(_host_has(e, CHAT_HOSTS) for p in pages for e in p.embeds) and not any(CHAT_TEXT_RE.search(p.text) for p in pages) \
            and not any(link.href.lower().startswith("sms:") or _host_has(link.href, CHAT_LINKS) or CHAT_TEXT_RE.search(link.text) for p in pages for link in p.links):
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
    why = {"no_website": "they have no website", "site_down": "their website is down", "not_secure": "their site opened without https",
           "not_mobile": "their site is not built for phones", "no_booking": "we found no online booking (check first)",
           "no_chat": "we found no chat or text us option (check first)", "no_contact_online": "we found no email address or contact form (check first)"}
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
_OWN_TEAM_RE = re.compile(r"\b(?:our (?:\w+ ){0,2}(?:team|staff|department|translators?|technicians?|crew))\b", re.I)   # they have it already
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
    from gambit.outreach.qualify import NO_PITCH_RE   # qualify reads this module's rules too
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
                if len(found) < enough or NO_PITCH_RE.turns_away(sentence) or _SELLS_RE.search(sentence) or _OWN_TEAM_RE.search(sentence):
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
