"""Deterministic qualification with evidence (2026-11-21). Generalized from the Outreach Agent engine's
``qualify_commercial`` (commit 97e0b77): any service, any buyer kind from ``buyers.BUYER_KINDS``.

Rules kept from the engine: the work site must be in the user's cities or ZIP codes and a headquarters line never counts;
an address is used only when the organization published it on its own domain; an address inside instruction like text is
ignored; generic inboxes are held; form only or portal only contacts are held and never guessed. No model is used."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from gambit.outreach.buyers import RunInputs, split_place
from gambit.outreach.htmlparse import INJECTION_RE, SINGLE_EMAIL_RE, Page, clean_excerpt, sentences

UNSUITABLE_LOCAL = {"reservations", "reservation", "booking", "bookings", "groups", "events", "careers", "jobs", "hr",
                    "press", "media", "marketing", "sales", "guestservices", "frontdesk", "concierge", "billing",
                    "accounts", "support", "leasing", "rentals", "tenants", "noreply", "donotreply", "no.reply", "privacy",
                    "legal", "abuse", "webmaster", "postmaster", "residents", "applications", "employment"}
UNCERTAIN_LOCAL = {"info", "contact", "mail", "general", "inquiries", "enquiries", "team", "us"}
# 2026-12-21: a decision maker's own inbox (ceo@) can act on an offer; it was read as a general inbox
EXTRA_BUYING_LOCAL = {"hello", "ceo", "founder", "cofounder", "president", "director", "proprietor"}
# 2026-12-13 (owner): a general inquiry address the business published itself (info@, contact@ and similar) can be
# written to; cards.email_group counts it toward the email-ready target when the business fits. The reason below marks
# it, so the counter and the cards read the same thing.
GENERAL_INBOX_REASON = "general inbox"
# a designated inbox (billing@, careers@, support@...) is for something else, unless the page offering it says it is
# for vendors or businesses proposing services
VENDOR_INBOX_RE = re.compile(r"\b(?:vendors?|suppliers?|service providers?|solicitations?|business (?:proposals?|"
                             r"opportunit(?:y|ies))|partnership (?:inquiries|enquiries|requests|proposals?))\b", re.I)

ADDR_RE = re.compile(r"([A-Z][a-z]+(?: [A-Z][a-z]+){0,2}),\s*([A-Z]{2})\.?(?:\s+(\d{5}))?\b")
ZIP_RE = re.compile(r"\b(\d{5})\b")
HQ_RE = re.compile(r"headquarter|corporate office|head office|\bhq\b|main office|mailing address|p\.?\s?o\.? box", re.I)
# 2026-12-12 (buyer intent): a page sentence is never a request to the user. Two kinds of sentence are kept as plain
# observations instead. A vendor page (buying side: "we are accepting proposals from service providers") says how the
# organization buys; it has no date, no status and no match to the user's offer, so it is not a verified request. A call
# to action (selling side: "request a free quote", "book now") is what the organization offers its own customers.
SENTENCE_LIMIT = 400   # 2026-12-21: longer is a menu or a footer ("RFPs Send RFPs to info@..."), not a sentence
VENDOR_PAGE_RE = re.compile(
    r"\b(?:rfps?|rfqs?|requests? for (?:proposals?|qualifications?|bids?)|bid opportunit\w*|"
    r"(?:accepting|seeking|inviting|soliciting|invites?|welcomes?)\s+(?:\w+\s+){0,3}?(?:proposals?|bids?|vendors?|suppliers?|"
    r"subcontractors?|(?:service )?providers?)\b|(?:vendor|supplier|subcontractor) (?:registration|applications?|"
    r"opportunit\w*|information)|become an? (?:approved )?(?:vendor|supplier|subcontractor))", re.I)
CALL_TO_ACTION_RE = re.compile(
    r"\b(?:(?:request|get|ask for|schedule|book|claim)\s+(?:a |an |your |our )?(?:free |no obligation |same day )?"
    r"(?:quote|estimate|appointment|consultation|service call|inspection)s?|free (?:quote|estimate|consultation|inspection)s?|"
    r"book (?:now|online|today)|call (?:us )?(?:now|today)|contact us (?:today|now|for))", re.I)
PORTAL_RE = re.compile(r"portal|register as a (vendor|supplier)|supplier registration|vendor registration", re.I)
NO_EMAIL_RE = re.compile(r"(do not|does not|don't|cannot|will not) accept[^.]{0,60}(email|e mail)|"
                         r"not accept[^.]{0,40}solicitations by email|only through (our|the) portal", re.I)
FORM_RE = re.compile(r"contact form|<form|use our form|fill out", re.I)
_TITLE = (r"(?:Manager|Director|Coordinator|Officer|Lead|Supervisor|Specialist|Administrator|Buyer|Agent|Engineer|Owner|"
          r"Principal|President|Partner|Founder|Proprietor|Superintendent|Dean|Head of [A-Z][a-z]+|"
          r"CEO|COO|CFO|CTO|CMO|VP\b)")   # 2026-12-21: decision makers named by acronym or "Head of" too
# 2026-12-21: "Name - Title", "Name | Title" and "Name (Title)" as well as "Name, Title"
NAME_TITLE_RE = re.compile(rf"([A-Z][a-z]+(?:[ '][A-Z][a-z]+){{1,2}})(?:,|\s[-\u2013\u2014|]|\s\()\s*((?:[A-Z][a-z]+ ){{0,3}}{_TITLE})")
SENIOR_RE = re.compile(r"Owner|Founder|President|Principal|Partner|Proprietor|CEO|COO|Chief|Director|General Manager|Head of")
TITLE_NAME_RE = re.compile(rf"((?:[A-Z][a-z]+ ){{0,3}}{_TITLE})\s*:\s*([A-Z][a-z]+(?:[ '][A-Z][a-z]+){{1,2}})")


@dataclass
class EvidenceItem:
    evidence_id: str
    kind: str          # site | demand | role
    url: str
    excerpt: str
    retrieved_at: str
    data: dict = field(default_factory=dict)


@dataclass
class Decision:
    decision: str      # qualified | held | skipped
    reason: str
    demand_level: str | None = None   # "fit" (inferred). 2026-12-12: no longer "demand"; older rows may say so
    site_city: str | None = None
    site_zip: str | None = None
    contact_name: str | None = None
    role: str | None = None
    contact_email: str | None = None
    email_status: str | None = None   # published (on the organization's own domain), never constructed
    next_action: str | None = None
    evidence: list[EvidenceItem] = field(default_factory=list)
    fit_score: int | None = None      # AI fit score 1 to 10 (None: no AI analysis)
    fit_reason: str | None = None
    background: list = field(default_factory=list)   # 2026-11-23: the fit check's background sentences (FitReason)
    distance: tuple[float, str] | None = None         # 2026-11-26: (miles, run place) when placed by the 25 mile area
    customer_portal: bool = False
    no_email: bool = False                            # 2026-11-26 review C1: they refuse email or want their portal


LEGACY_DEMAND_REASON = "in your area, asking for providers, contact published on their site"


def shown_reason(reason: str) -> str:
    """2026-12-12: a reason saved before the buyer intent fix, read for display. "Asking for providers" came from a sentence
    on their own site (often their own quote button), never from a request to the user, so it is shown as a fit."""
    text = str(reason or "")
    if text == LEGACY_DEMAND_REASON:
        return "in your area and a fit, contact published on their site"
    return text.replace("asking for providers", "a fit")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


# 2026-12-23 (independent test): "No solicitations. Please do not send us sales emails" and "We are not accepting proposals from
# vendors" are a no, wherever they stand. Not "do not email us medical information": that is no refusal of an offer.
_NT = r"n['\u2019]?t"
# People and mail that a small business names on its website only to turn them away: the word itself is enough. Its own sales team, a promise to
# its customers ("no pushy salespeople") and a job advert use the same words, and are told apart below.
_NAMED_TO_REFUSE = re.compile(
    r"\b(?:solicit(?:ors?|ing|ations?|ed)?|sales(?:people|persons?|m[ae]n|women)|sales (?:people|persons?|reps?|representatives?|agents?|calls?|callers?|pitch\w*|visits?|visitors?|e-?mails?|messages?|inquiries|enquiries|lists?|solicitations?)|"
    r"(?:drug|pharma\w*|vendor|product|company|outside|supplier) (?:reps?|representatives?)|marketing (?:calls?|e-?mails?|messages?|pitch\w*)|pitch us|do not call list|door[- ]to[- ]door|cold[- ](?:call\w*|e-?mail\w*|pitch\w*|outreach|messages?)|unsolicited(?! (?:reviews?|testimonials?|feedback|praise|letters?|comments?|recommendations?))|telemarket\w*|robo-?calls?|marketers?|peddlers?|"
    r"promotional (?:e-?mails?|materials?|messages?|offers?|mail)|junk (?:e-?)?mail|spammers?|business development|commercial (?:messages?|offers?|e-?mails?|mail)|(?:trying|want\w*|here|like|hoping|looking|going) to (?:sell|pitch)(?: \w+)? (?:us|something|anything|to us)|"
    r"(?:are|be) selling (?:something|anything|a|your|to us|us)|sell (?:us|to us)|here to sell|vendedor(?:es|as)?|publicidad|vender(?:nos|me)?|correos de ventas|llamadas de ventas|ofertas comerciales|propuestas comerciales)\b", re.I)
_PROMISE = re.compile(r"\b(?:pushy|commission\w*|high[- ]pressure|hard|slick|sleazy|annoying|aggressive|gimmick\w*|obligation|pressure|hassle)\b|\bno sales pitch(?:es)?\b(?=[,.]? ?(?:just|only|no|and no|$))|\b(?:hiring|careers?|apply|resume|position|join (?:us|our)|we help|our (?:clients|customers))\b|"
                      r"\bwe(?:['\u2019]re| are) not (?:sales|here to sell|trying to sell)|\bwithout (?:a|the|any) sales\b", re.I)
# Words that are about business as often as about being sold to: these need "we do not want it" beside them
_COULD_BE_SOLD = re.compile(r"\b(?:(?<!street )vendors?|suppliers?|agents?|brokers?|sellers?|proposals?|bids?|pitch(?:es|ing)?|(?:business|service|services|sales|marketing|design|loan|commercial|unwanted) offers?|offers? (?:of|for|from)|offer (?:us|their|your)|marketing|advertising|advertisers?|"
                            r"advertisements?|ads|seo|web ?(?:site )?design\w*|mailing lists?|newsletters?|contractors?|reps|representatives|flyers|brochures|(?:new|better) website|(?:vendor|supplier|business) inquiries|(?:outside|other|outsourced|additional|new|any) (?:companies|businesses|firms|services|help|providers?|partners?)|companies|agencies|firms|services|loans?|"
                            r"ventas?|proveedores|propuestas|ofertas|servicios)\b", re.I)
_DO = rf"(?:do not|don['\u2019]?t|does not|doesn['\u2019]?t|are not|aren['\u2019]?t|is not|isn['\u2019]?t|will not|won['\u2019]?t|cannot|can['\u2019]?t|never|no longer|not currently|not presently)"
_NOT_WANTED = re.compile(
    rf"\b(?:we|i|our (?:\w+ )?(?:office|staff|team|owner|company|practice|manager)|this (?:office|inbox|address|e-?mail|mailbox)|the owner)(?:['\u2019]re|['\u2019]m)? (?:\w+ )?(?:{_DO}|not)(?: \w+){{0,2}} (?:need|want|work with|working with|buy|buying|use|take|taking|tak\w+|accept\w*|read\w*|repl\w+|respond\w*|"
    r"answer\w*|return\w*|consent|consider\w*|review\w*|interested|looking|seeking|adding|hiring|in the market|open to|meet\w*|see\b|for)\b|"
    r"\bnot (?:looking for|interested in|in the market|accepting|taking|seeking|adding|open to|welcome|wanted|needed at)\b|\b(?:politely )?declin\w+\b|\bnot (?:be )?(?:forwarded|seen)\b|\bnot be (?:read|answered|returned|accepted|opened|considered|reviewed)\b|"
    r"\b(?:please|kindly|do|and|to|must|should|may|ask that \w+|ask \w+)(?: \w+){0,2} (?:not|never) (?:to )?(?:e-?mail|call|contact|write|send|add (?:us|this|me|our)|pitch|approach|visit|drop|stop by|ask|solicit|message|phone|use this)\b|\brefrain\b|\bkeep out\b|\bstay away\b|\bturned away\b|\basked to leave\b|"
    r"\b(?:roster|list|calendar|schedule)\b.{0,20}\bfull\b|\bfull (?:roster|list)\b|\bin[- ]house\b.{0,40}\b(?:not|no|never|don)|\bthrough (?:our |the )?(?:\w+ )?(?:corporate|purchasing|procurement|head office|headquarters)\b|\bno,? (?:e-?mails?|calls?|messages?|more)\b(?! fees?)|"
    r"\b(?:trash|recycling bin|deleted|discarded|ignored|unread|blocked|unwelcome|prohibited|forbidden|not allowed|reported as (?:spam|junk)|marked as (?:spam|junk)|read none)\b|\bwrong (?:address|place|inbox|number|e-?mail|door)\b|\b(?:take|remove|leave) (?:us|this address|me) (?:off|from|out)\b|"
    r"\b(?:no|ni|sin) (?:nos |me |se )?(?:acept\w+|env[i\u00ed]\w*|llam\w+|escrib\w+|recib\w+|mand\w+|queremos|necesitamos|atend\w+)|\bprohibid[ao]s?\b", re.I)
_OTHER_MAIL = re.compile(r"\b(?:stop|quit) (?:asking|calling|e-?mailing|contacting|sending|writing|messaging)\b|\balready (?:have|work with|use) (?:an? |our (?:own )?)[^.!?]{0,40}\b(?:company|person|provider|vendor|service|team|agency|contractor|guy|firm)\b|"
                         r"^\W*(?:sorry,? )?no (?:vendors?|agents?|brokers?|suppliers?|agencies|marketing|ads)\W*$|\bnot looking to (?:switch|change)\b|\b(?:other|any (?:e-?mails?|messages?|calls?)|anything else|everything else|all else)\b.{0,60}\b(?:discard\w*|delet\w*|ignor\w*|trash\w*|not (?:be )?(?:read|answered|returned|seen))\b", re.I)
_OWNED = re.compile(r"\b(?:our|my|your)(?: [\w-]+)?\s$", re.I)
# A privacy notice, how to cancel, what an offer is worth: nobody is turned away
_ELSEWHERE_SAID = re.compile(rf"\bshar(?:e|es|ing)\b|\b(?:we|will|not|never|{_NT}) (?:sell|rent|trade|disclose)\b(?! (?:to us|us))|\bdisclos\w*|\bprivacy\b|\bpersonal (?:information|data)\b|\byour (?:information|data|e-?mail address|details|card|name)\b|\bcookies\b|\bthird[- ]part(?:y|ies)\b|"
                             rf"\byou(?:['\u2019]ll| will) (?:never|not) (?:get|receive|hear|see)\b|\bwe(?:['\u2019]ll| will)? (?:never|do not|don['\u2019]t|won['\u2019]t|will not) (?:send|call|spam|e-?mail|pressure|charge)\b|{_NT} just\b|\bnot (?:just|only|valid)\b|^\W*to (?:cancel|change|reschedule|book)\b|"
                             r"\bno \w+ (?:is )?too (?:big|small)\b|\b(?:medicare|medicaid|hmo|ppo|insurance (?:plans?|companies|providers?|networks?))\b", re.I)


class _Refusal:
    """A sentence that turns sellers away. Two ways: it names people or mail that a business names only to refuse them, or it says "we do not
    want this" about something that could be sold to it. It only ever holds a lead for its owner, who sees the sentence and can approve the
    lead, so being careful costs a press and never a customer (three independent tests, 2026-12-23: lists of phrases missed most of them)."""

    def turns_away(self, part: str) -> bool:
        if not part.strip() or len(part) >= 400 or _ELSEWHERE_SAID.search(part):
            return False
        theirs = lambda m: not _OWNED.search(part[:m.start()]) or re.match(r" lists?\b", part[m.end():], re.I) is not None or re.search(r"\byour (?:sales|mailing)", part, re.I) is not None  # noqa: E731
        if not _PROMISE.search(part) and any(theirs(m) for m in _NAMED_TO_REFUSE.finditer(part)):
            return True
        if _OTHER_MAIL.search(part):
            return True
        return _NOT_WANTED.search(part) is not None and any(theirs(m) for m in _COULD_BE_SOLD.finditer(part))

    def search(self, text: str) -> re.Match[str] | None:
        for part in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
            if self.turns_away(part):
                return re.search(re.escape(part.strip()), text)
        return None


NO_PITCH_RE = _Refusal()
_GONE_RE = re.compile(
    r"\b(?:permanently closed|closed permanently|closed (?:our|its|their) doors|out of business|no longer (?:in business|open|operating)|going out of business)\b|"
    r"\b(?:we|have|has|are|is) (?:now |have |has |are |is )?(?:closing|closed) (?:for good|forever|permanently|our doors|down)\b|\bour (?:last|final) day (?:is|was|of business)\b|\bstore closing\b|\bretired and closed\b|"
    r"\b(?:practice|office|clinic|shop|store|restaurant|bakery|studio|business|company) (?:is|has) (?:now )?(?:closed|closing)\b(?! (?:on|for (?:lunch|the)|sundays?|mondays?|weekends?|today|between|from|until|at))|\bserved our last \w+(?! at\b)\b", re.I)
_FOR_SALE_RE = re.compile(r"\b(?:this |the )?domain(?: name)? (?:\S+ )?(?:is|may be) (?:for sale|available|parked)\b|\bbuy this (?:\w+ )?domain\b|\b(?:web ?)?page is parked\b|\bparked (?:free|domain)\b|\bdomain for sale\b", re.I)


_STOPPED = re.compile(r"\b(?:will not|won['\u2019]t|not|never) (?:be )?re-?open\w*|\bno longer (?:see|seeing|serv\w+|accept\w*|tak\w+|offer\w*|treat\w*)\b[^.!?]{0,30}\b(?:patients|customers|clients|guests|orders|students|members|here)\b|\bmerged with\b|\bclosed until further notice\b|"
                      r"(?<!are )(?<!be )(?<!is )(?<!'re )\bclosed on (?:january|february|march|april|may|june|july|august|september|october|november|december) \d|\bthis location is (?:now )?closed\b(?! (?:on|for|\w+days?))|\b(?:have|has) (?:now )?(?:shut down|closed (?:our|its|their) (?:\w+ )?(?:office|store|shop|location|studio|clinic))\b|"
                      r"\b(?:our|the) (?:final|last) (?:service|day|show|class|meal|shift|order|sale|night|performance)s? (?:was|is|will be)\b|\bhung up (?:his|her|their|our)\b|\b(?:has|have|is|are) (?:now )?retir(?:ed|ing)\b|\bafter \d+ \w*\s?years,? (?:we|i)(?: are| have|['\u2019]re|['\u2019]ve)? (?:clos|retir|say)\w*", re.I)
_MOVED = re.compile(r"\b(?:relocated|moved|moving|relocating) to ([A-Z][a-z]+(?: [A-Z][a-z]+)?),? ([A-Z]{2})\b")
_LONG_AGO = re.compile(r"\b(?:next door|the old|former(?:ly)?|across the street|used to|back in|summer hours|winter hours|holiday hours|early)\b|\b(?:1[89]\d\d|200\d|201\d)\b", re.I)


def not_trading(pages: list[Page]) -> str:
    """Why there is no business here to write to, or "": the web address is for sale."""
    home = pages[0] if pages else None
    said = "\n".join([home.title or "", home.text])[:20_000] if home else ""
    return "this web address is for sale, so there is no business behind it" if _FOR_SALE_RE.search(said) else ""


def says_closed(pages: list[Page], names_city: Callable[[str, str], bool] | None = None) -> str:
    """The sentence on their home page that says they have closed, retired or moved away, or "". The lead is held with that sentence
    shown, never dropped: a sentence about the theater next door reads much the same."""
    home = pages[0] if pages else None
    if home is None:
        return ""
    said = "\n".join([home.title or "", home.text])[:20_000]
    went_on = re.search(r"\bnew (?:location|address|shop|store|home)\b|\b(?:find|visit|see) us (?:now )?(?:at|on)\b|\bnow at \d|(?<!not )(?<!n['\u2019]t )(?<!not be )\bre-?open(?:ed|ing|s)\b|\b(?:we|have|has|we['\u2019]ve) (?:\w+ )?(?:moved|relocated)\b", said, re.I)
    for s in re.split(r"(?<=[.!?])\s+|\n+", said):
        away = _MOVED.search(s)
        if away and names_city is not None and not names_city(away[1], away[2]):
            return " ".join(s.split())[:200]
        if (_STOPPED.search(s) or _GONE_RE.search(s) and not went_on) and not _LONG_AGO.search(s) and len(s) < 400:
            return " ".join(s.split())[:200]
    return ""


_REFUSAL = re.compile(r"\b(?:no (?:unsolicited|solicitations?|cold (?:calls|emails))|"
                      r"do not (?:contact|solicit|email|send unsolicited)|portal only|no sales (?:calls|emails))\b", re.I)
_CUSTOMER_PORTAL = re.compile(
    r"\b(?:patient|pet|tenant|resident|owner|payment|billing|scheduling|client|customer|donor)\s+portal\b", re.I)


def review_restricted(text: str) -> bool:
    text = " ".join(text.split())
    if NO_EMAIL_RE.search(text) or _REFUSAL.search(text) or NO_PITCH_RE.search(text):
        return True
    if not PORTAL_RE.search(text):
        return False
    # Only exempt clearly labelled customer tools. Leave ambiguous and supplier portals blocked.
    if re.search(r"\b(?:vendor|supplier|contractor)s?\b[^.\n]{0,70}\bportal\b", text, re.I):
        return True
    other, count = _CUSTOMER_PORTAL.subn("", text)
    if count:
        other = re.sub(r"\byour portal\b", "", other, flags=re.I)
    return bool(PORTAL_RE.search(other))


def phone_joined_to_email(email: str) -> bool:
    """Adjacent inline phone and email links can become one string of text."""
    return bool(re.match(r"^(?:\d[-.]?){10,}[a-z]", email, re.I))


def _same_org(email: str, domain: str) -> bool:
    d = email.rsplit("@", 1)[-1].lower()
    return d == domain or d.endswith("." + domain)


# 2026-12-13 (Leads first-run review): many small businesses publish a mailbox on another domain (a Gmail address, or an
# older company domain) as a mailto link on their own site, and every one of them used to be dropped. Such an address is
# kept only when the business itself links it on its own page, it is not a web platform's or a site builder's address,
# it is not in a "website by" credit, and it is a common mailbox provider or carries the business's own name. It counts as
# published by the business; nobody has checked that it delivers.
FREE_MAILBOX_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "rocketmail.com", "outlook.com", "hotmail.com", "live.com",
    "msn.com", "aol.com", "icloud.com", "me.com", "mac.com", "comcast.net", "att.net", "sbcglobal.net", "verizon.net",
    "cox.net", "charter.net", "frontier.com", "earthlink.net", "protonmail.com", "proton.me", "zoho.com", "gmx.com",
    "mail.com", "pacbell.net", "bellsouth.net"})
PLATFORM_MAIL_RE = re.compile(r"(?:^|\.)(?:wix|wixpress|squarespace|godaddy|secureserver|wordpress|weebly|shopify|sentry|"
                              r"example|mailchimp|hubspot|duda|jimdo|yola|webflow|cloudflare|google|facebook|yelp|angi|"
                              r"homeadvisor|thumbtack)\.", re.I)
CREDIT_RE = re.compile(r"\b(?:designed|powered|built|hosted|developed|maintained|managed|created) by\b|"
                       r"\b(?:website|web site|site|web design) by\b", re.I)


OWN_NAME_MIN = 5   # characters the mail domain and the site or business name must share from the start


def own_mailbox(email: str, domain: str, organization: str, mailto_context: str | None) -> bool:
    """A mailbox on a different domain that the business itself publishes (see FREE_MAILBOX_DOMAINS above)."""
    if mailto_context is None or CREDIT_RE.search(mailto_context):
        return False   # only a mailto link the business placed on its own page, never a footer credit
    mail_domain = email.rsplit("@", 1)[-1].lower()
    if PLATFORM_MAIL_RE.search("." + mail_domain):
        return False
    if mail_domain in FREE_MAILBOX_DOMAINS:
        return True
    # 2026-12-13 (review): the whole names must start the same way ("summit-roofing-co.com" for summitroof.example or
    # "Summit Roofing"), never a short word found inside another name ("care" in "healthcaresmiles")
    mail = re.sub(r"[^a-z0-9]", "", mail_domain.rsplit(".", 1)[0])
    site = re.sub(r"[^a-z0-9]", "", domain.lower().rsplit(".", 1)[0])
    org = re.sub(r"[^a-z0-9]", "", (organization or "").lower())
    return any(len(name) >= OWN_NAME_MIN and (mail.startswith(name) or (len(mail) >= OWN_NAME_MIN and name.startswith(mail)))
               for name in (site, org) if name)


def _places(sentence: str, cities: set[str]) -> list[tuple[str, str | None, str]]:
    """(city, zip, state) triples: 'City, ST 12345' addresses plus bare mentions of the user's own cities."""
    found = [(m.group(1), m.group(3), m.group(2)) for m in ADDR_RE.finditer(sentence)]
    for city in cities:
        if re.search(rf"\b{re.escape(city)}\b", sentence, re.I) and not any(_norm(c) == city for c, _, _ in found):
            found.append((city.title(), None, ""))
    if not found:
        found = [("", z, "") for z in ZIP_RE.findall(sentence)]
    return found


def _name_title(text: str) -> tuple[str | None, str | None]:
    m = NAME_TITLE_RE.search(text)
    if m:
        return m.group(1), m.group(2).strip()
    m2 = TITLE_NAME_RE.search(text)
    if m2:
        return m2.group(2), m2.group(1).strip()
    return None, None


# Words that stand where a name would and are none: "Locally Owned, Owner operated", "Property Manager: Valley Oak Apartments"
_NOT_NAMES = frozenset("""best top great dentist dentists doctor plumber plumbers roofer roofers bakery baker cafe coffee lawyer attorney attorneys electrician stylist chef locally family woman women veteran minority owned operated owner general property project office front main senior junior assistant regional
district our your the meet about contact call email team staff customer client vendor vendors guest sales service services business company apartments apartment homes
properties property realty group center centre management llc inc partners associates church school clinic dental medical law firm shop store restaurant street avenue road
north south east west new san santa los las el la fort saint mount valley oak elm park hill hills lake river county city state monday tuesday wednesday thursday friday
saturday sunday january february march april may june july august september october november december""".split())
_REVIEW_LINE = re.compile(r"[\u201c\u201d\"\u2605]|\b(?:testimonials?|reviews?|reviewed|stars?|happy customers?|clients? say|customers? say|says|wrote|loved?|thank(?:s|ful)?|late|passed away|in memory|memorial|retired|emeritus|former(?:ly)?|founded by|"
                          r"(?:18|19)\d\d\s*(?:-|\u2013|to)\s*(?:19|20)\d\d)\b", re.I)


def _is_person(name: str, org: str) -> bool:
    words = name.lower().replace("'", " ").split()
    own = set(re.findall(r"[a-z]+", (org or "").lower()))
    return 2 <= len(words) <= 4 and words[0] not in _NOT_NAMES and words[-1] not in _NOT_NAMES and not set(words) <= own


def _fits_mailbox(name: str, local: str) -> bool:
    """bill@ is Bill; druiz@, dana.ruiz@ and drsmith@ carry the name; bill@ is never Sue."""
    words = [w for w in re.split(r"[ ']", name.lower()) if w]
    first, last, bare = words[0], words[-1], re.sub(r"[^a-z]", "", local.lower())
    return bare in (first, last, first[0] + last, first + last[0], last + first[0]) or len(first) > 2 and bare.startswith(first) or len(last) > 3 and last in bare \
        or len(bare) > 2 and first.startswith(bare)


def _person_at(email: str, pages: list[Page], org: str, role_inboxes: set[str]) -> tuple[str | None, str | None]:
    """(name, title) of the person an address belongs to, or nobody (independent test, 2026-12-23). A greeting with the wrong name is
    worse than none, so a name counts only when the address carries it, or when the address is a role's (office@, manager@) and exactly
    one person is named beside it. A review's author and words that are no name never count."""
    local = email.split("@")[0]
    beside: dict[str, str] = {}
    for page in pages:
        for block in page.blocks:
            at = [n for n, line in enumerate(block.lines) if email.lower() in line.lower()]
            if not at and email.lower() not in block.text.lower():
                continue
            lines = [block.heading, *block.lines]
            near = range(max(0, at[0]), min(len(lines), at[-1] + 3)) if at else range(len(lines))
            for n, line in enumerate(lines):
                if _REVIEW_LINE.search(line):
                    continue
                found = [(m.group(1), m.group(2).strip(), line[m.end():]) for m in NAME_TITLE_RE.finditer(line)] + [(m.group(2), m.group(1).strip(), line[m.end():]) for m in TITLE_NAME_RE.finditer(line)]
                for name, title, after in found:
                    if not _is_person(name, org) or re.match(r"\s*(?:of|at)\s+[A-Z]", after) or re.match(r"\s+(?:Apartments?|Homes|Properties|Realty|Group|Center|LLC|Inc)\b", after):
                        continue
                    if _fits_mailbox(name, local):
                        return name, title
                    if n in near:
                        beside.setdefault(name, title)
    if local.lower() in role_inboxes and len(beside) == 1:
        return next(iter(beside.items()))
    return None, None


def qualify(org: str, domain: str, pages: list[Page], inputs: RunInputs, retrieved_at: str,
            area_confirmed: tuple[str, str, str] | None = None,
            near: Callable[[str, str, str], tuple[float, str] | None] | None = None) -> Decision:
    """``area_confirmed``: (city, verbatim address quote, page url) from a checked AI location quote (round 2).
    ``near`` (2026-11-26, Outreach Pro): (city, state, zip) -> (miles, run place) when within the run's 25 miles."""
    # 2026-12-12 (Leads): a run city may carry its state ("Escondido, CA"); a page names the city alone, so mentions are
    # found by the city name and an address in another state is not a match (inputs.names_city)
    cities = {_norm(split_place(c)[0]) for c in inputs.cities}
    zips = set(inputs.zips)
    anywhere = inputs.no_area   # 2026-12-08: no area to check (2026-12-13: nor for Nationwide)
    buying_local = set(inputs.kind.role_words) | EXTRA_BUYING_LOCAL
    d = Decision(decision="held", reason="")
    gone = not_trading(pages)
    if gone:   # 2026-12-23: a web address for sale is nobody's customer
        d.decision, d.reason = "skipped", gone
        return d

    def evidence(kind: str, url: str, text: str, **data: object) -> None:
        d.evidence.append(EvidenceItem(f"R{len(d.evidence) + 1}", kind, url, clean_excerpt(text), retrieved_at,
                                       {k: v for k, v in data.items() if v not in (None, "", [])}))

    # ---- work sites (headquarters and mailing lines never count) ----
    distances: dict[tuple[str, str | None], tuple[float, str]] = {}
    in_area: list[tuple[str, str | None, str, str]] = []
    out_area: list[tuple[str, str | None, str, str]] = []
    hq: list[str] = []
    main_office: list[tuple[str, str | None, str, str, str]] = []   # a small business often calls its only address its main office
    for pg in pages:
        for block in pg.blocks:
            for line in block.lines:
                for s in sentences(line):
                    if INJECTION_RE.search(s):
                        continue
                    places = _places(s, cities)
                    if not places:
                        continue
                    if HQ_RE.search(s) or HQ_RE.search(block.heading):
                        hq += [c or z or "" for c, z, _ in places]
                        if re.search(r"\bmain office\b", s, re.I):
                            main_office += [(c, z, s, pg.url, st) for c, z, st in places]
                        continue
                    for city, z, state in places:
                        hit = anywhere or (z is not None and z in zips) or (bool(city) and inputs.names_city(city, state))
                        if not hit and near is not None:
                            far = near(city, state, z or "")
                            if far is not None:
                                distances[(city, z)] = far
                                hit = True
                        (in_area if hit else out_area).append((city, z, s, pg.url))

    if not in_area and not out_area and len({(c, z) for c, z, *_ in main_office}) == 1:
        city, z, s, url, state = main_office[0]
        far = near(city, state, z or "") if near is not None else None
        if far is not None:
            distances[(city, z)] = far
        (in_area if anywhere or far is not None or (z is not None and z in zips) or (bool(city) and inputs.names_city(city, state)) else out_area).append((city, z, s, url))

    # ---- observations about how they buy and what they sell (never a request to the user) ----
    vendor_page: tuple[str, str] | None = None
    offer: tuple[str, str] | None = None
    for pg in pages:
        for block in pg.blocks:
            if INJECTION_RE.search(block.text):   # words aimed at software spoil everything beside them
                continue
            for s in sentences(block.text):
                if len(s) > SENTENCE_LIMIT:
                    continue
                if CALL_TO_ACTION_RE.search(s):   # a seller's own button wins: it is about their customers
                    offer = offer or (s, pg.url)
                elif VENDOR_PAGE_RE.search(s) and not NO_PITCH_RE.search(s):
                    vendor_page = vendor_page or (s, pg.url)

    def observations() -> None:
        if vendor_page:
            evidence("vendor_page", vendor_page[1], vendor_page[0])
        if offer:
            evidence("offer", offer[1], offer[0])

    # ---- contacts published on the organization's own site ----
    buying, unsuitable, uncertain = [], [], []
    crossed: set[str] = set()   # published by the business on its own page, on another mail domain
    # only when the business publishes no address on its own domain: its own domain always wins
    own_domain_mail = any(_same_org(email, domain) for pg in pages for email, _heading in pg.emails)
    for pg in pages:
        for email, _heading in pg.emails:
            if phone_joined_to_email(email):
                continue
            if not _same_org(email, domain):
                if own_domain_mail or not own_mailbox(email, domain, org, pg.mail_context.get(email.lower())):
                    continue
                crossed.add(email.lower())
            lines = [ln for b in pg.blocks for ln in b.lines if email in ln]
            if not SINGLE_EMAIL_RE.fullmatch(email) or any(INJECTION_RE.search(ln) for ln in lines) \
                    or INJECTION_RE.search(pg.mail_context.get(email.lower(), "")):
                continue   # not one plain address, or it sits inside instruction like text: untrusted, ignored
            context = next((b.heading + ". " + b.text for b in pg.blocks if email in b.text), "")
            local = email.split("@")[0].lower()
            named = _name_title(context) != (None, None)
            if local in UNSUITABLE_LOCAL and VENDOR_INBOX_RE.search(context):
                buying.append((email, pg.url, context))   # the page says this inbox is for vendors and proposals
            elif local in UNSUITABLE_LOCAL:
                unsuitable.append((email, pg.url, context))
            elif local in buying_local or (local not in UNCERTAIN_LOCAL and named):
                buying.append((email, pg.url, context))
            else:
                uncertain.append((email, pg.url, context))

    portal = any(PORTAL_RE.search(b.heading + " " + b.text) for pg in pages for b in pg.blocks)
    email_refused = any(NO_EMAIL_RE.search(b.text) for pg in pages for b in pg.blocks)
    no_pitch = next((" ".join(s.split())[:200] for pg in pages for b in pg.blocks for s in sentences(b.heading + ". " + b.text) if NO_PITCH_RE.search(s) and not INJECTION_RE.search(s)), "")
    form_only = any(FORM_RE.search(pg.text) for pg in pages)

    if area_confirmed is not None and not in_area:   # the AI quoted an in-area address the patterns above missed, checked by fit.py
        city, quote, url = area_confirmed
        in_area = [(city, None, quote, url)]
    if not in_area and not anywhere:
        if out_area:
            where = sorted({c or z or "" for c, z, *_ in out_area})
            city, z, s, url = out_area[0]
            d.site_city, d.site_zip = city or None, z
            evidence("site", url, s, city=city, zip=z)
            extra = f"; a headquarters in {', '.join(sorted(set(hq)))} does not count" if hq else ""
            d.decision, d.reason = "skipped", f"work site is outside your area ({', '.join(where)}){extra}"
        else:
            d.reason = "where the work would happen is not shown on the organization's pages"
            d.next_action = "Confirm the location before contacting them"
        return d

    if in_area:
        city, z, s, url = in_area[0]
        theirs = next((a for a in out_area if a[1]), None)
        if theirs and not any(a[1] for a in in_area):   # they only mention the town ("our van visits Fresno"); their address is elsewhere
            city, z, s, url = theirs
        d.site_city, d.site_zip = city or None, z
        d.distance = distances.get((city, z))
        evidence("site", url, s, city=city, zip=z)

    closed = says_closed(pages, None if anywhere else inputs.names_city)
    look = f"their site may ask not to be sent offers: \u201c{no_pitch}\u201d" if no_pitch else f"their site may say they have closed or moved: \u201c{closed}\u201d" if closed else ""

    def held_to_read() -> Decision:
        """Held with the sentence shown and the address kept, so its owner can approve it when the sentence means something else."""
        if look:
            d.decision, d.reason, d.next_action, d.no_email = "held", look, "Read that sentence first. Approve them only if it does not mean you", bool(no_pitch)
        return d

    if email_refused or (portal and not buying):
        d.no_email = True
        d.reason = "the organization asks vendors to use a portal, not email"
        d.next_action = "Register through their portal"
        if not email_refused and not any(review_restricted(p.text) for p in pages):
            # An unrelated customer portal permits review only. Retain no_email and the hold.
            d.customer_portal = True
            d.reason = "the portal appears to be for customers. Check how the business accepts inquiries"
            d.next_action = "Review their published contacts"
        return d

    if buying:
        # 2026-12-21: among named contacts, a decision maker (owner, director, chief...) comes before other staff
        buying.sort(key=lambda b: (b[0].split("@")[0].lower() not in buying_local, _name_title(b[2]) == (None, None),
                                   not SENIOR_RE.search(_name_title(b[2])[1] or "")))
        email, eurl, context = buying[0]
        d.contact_email, d.email_status = email.lower(), "published"
        d.contact_name, d.role = _person_at(email, pages, org, buying_local | UNCERTAIN_LOCAL | UNSUITABLE_LOCAL | {"office", "manager", "owner", "admin"})
        d.role = d.role or "published business contact"
        evidence("role", eurl, context, email=d.contact_email, contact_name=d.contact_name, title=d.role,
                 cross_domain=d.contact_email in crossed)
        observations()
        d.demand_level = "fit"   # inferred: nothing on their own pages is a request to the user
        d.reason = ("in your area and a fit, their site has a vendor page (not a request to you), contact published on "
                    "their site" if vendor_page else "in your area and a fit, contact published on their site")
        d.decision = "qualified"
        d.next_action = inputs.next_step
        return held_to_read()

    if unsuitable and not uncertain:
        email, eurl, context = unsuitable[0]
        locals_ = ", ".join(sorted({e.split("@")[0] for e, *_ in unsuitable}))
        d.decision, d.reason = "skipped", f"the published inboxes ({locals_}) cannot act on this"
        return d
    if uncertain:
        email, eurl, context = uncertain[0]
        d.contact_email, d.email_status = email.lower(), "published"
        d.demand_level = "fit"
        evidence("role", eurl, context, email=d.contact_email, cross_domain=d.contact_email in crossed)
        observations()
        d.reason = f"{GENERAL_INBOX_REASON} {d.contact_email} may not reach the right person"
        d.next_action = "Approve it if you are happy to write to this inbox"
        return held_to_read()
    d.reason = "no published email (contact form or phone only)" if form_only else "no published email on their site"
    d.next_action = "Find the right contact yourself"
    return held_to_read()
