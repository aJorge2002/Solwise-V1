"""Review-only research on one business's public site. No address generation or mailbox probes."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any
from urllib.parse import urldefrag, urlsplit

from gambit.outreach.cards import ROLE_LOCAL
from gambit.outreach.details import free_details
from gambit.outreach.needs import contact_form
from gambit.outreach.htmlparse import INJECTION_RE, SINGLE_EMAIL_RE, Page, parse
from gambit.outreach.qualify import (CREDIT_RE, FREE_MAILBOX_DOMAINS, PLATFORM_MAIL_RE,
                                     UNSUITABLE_LOCAL,
                                     _same_org, own_mailbox, phone_joined_to_email, review_restricted)
from gambit.outreach.sources import Candidate, domain_of
from gambit.research.safe_fetch import FetchBlocked

MAX_ATTEMPTS = 6
MAX_CONTACTS = 5
Unavailable = Callable[[set[str]], set[str]]
_PRIORITY = [re.compile(pattern, re.I) for pattern in (
    r"\b(?:vendors?|suppliers?|procurement|purchasing)\b",
    r"\b(?:contact(?: us)?|reach us|get in touch)\b",
    r"\b(?:leadership|staff|team|people|management|directory|facilities)\b",
    r"\b(?:locations?|offices?|about|company|partners?|our story|who we are|connect|administration)\b",
)]
_UNRELATED_LINK = re.compile(r"\b(?:contact lens(?:es)?|join (?:our|the) team|careers?|vacancies|jobs|open positions)\b", re.I)
_SHARED = ROLE_LOCAL | {"facilities", "suppliers", "hello", "office", "admin", "vendors", "purchasing", "procurement", "operations"}
_ADDRESS = re.compile(r"(?<![\w.%+'@-])[\w.%+-]{1,64}@[\w.-]{1,253}(?![\w@-])")
_NAME = re.compile(r"[^\W\d_][^\W\d_'\-]*(?:['\-][^\W\d_]+)*(?: [^\W\d_][^\W\d_'\-]*(?:['\-][^\W\d_]+)*){1,3}")
_ROLE = re.compile(r"\b(?:owner|founder|ceo|cfo|cto|coo|cio|vp|president|director|principal|partner|"
                   r"manager|administrator|buyer|supervisor|coordinator|head|officer)\b", re.I)
_SERVICE_ROLES = [
    (r"clean\w*|landscap\w*|plumb\w*|roof\w*|hvac|paint\w*|maintenance|janitorial|construction|security cameras?|alarm systems?",
     r"facilit\w*|property|maintenance|operations|grounds"),
    (r"fleet|trucking|vehicle repairs?|logistics", r"fleet|transportation|operations"),
    (r"catering|event planning|event rentals?|conference", r"events?|hospitality|conference"),
    (r"seo|advertising|marketing|design|branding|social media|photography|website\w*|printing|printed \w+|brochures?",
     r"marketing|communications|brand|digital"),
    (r"software|cybersecurity|network\w*|it support|technology", r"it|technology|cto|cio|systems"),
    (r"account\w*|bookkeep\w*|tax|payroll|financial", r"finance|cfo|accounting|controller|business manager"),
    (r"hiring|recruit\w*|staffing|training", r"hr|talent|human resources|people"),
]


def _rank(title: str, service: str, email: str) -> tuple[int, str]:
    for offer, role in _SERVICE_ROLES:
        if re.search(rf"\b(?:{offer})\b", service, re.I) and re.search(rf"\b(?:{role})\b", title, re.I):
            return 5, "Role related to your service"
    local = email.partition("@")[0]
    if local in {"procurement", "purchasing", "vendors"} or re.search(r"procurement|purchasing|buyer", title, re.I):
        return 4, "Purchasing contact"
    # 2026-12-19 (contact intelligence): services an office or practice manager usually buys for a small business
    if (re.search(r"\b(?:clean\w*|janitorial|office supplies|pest control|water delivery|coffee service|it support|"
                  r"printers?|copiers?|shredding|uniforms?|mats?)\b", service, re.I)
            and re.search(r"\b(?:office|practice) manager\b", title, re.I)):
        return 3, "Office operations"
    if re.search(r"\b(owner|founder|president|ceo|principal|partner)\b", title, re.I):
        return 3, "Business leadership"
    if title:
        return 2, "Staff role"
    return (0, "General inbox") if _shared(email) else (1, "Published address")


def _valid(email: str) -> bool:
    if len(email) > 254 or not SINGLE_EMAIL_RE.fullmatch(email):
        return False
    local, host = email.split("@")
    if phone_joined_to_email(email):
        return False
    return (len(local) <= 64 and not local.startswith(".") and not local.endswith(".") and ".." not in email
            and local.partition("+")[0] not in UNSUITABLE_LOCAL | {"no-reply", "do-not-reply"}
            and all(len(part) <= 63 and not part.startswith("-") and not part.endswith("-") for part in host.split(".")))


_BUSINESS_TYPES = frozenset("""
    Organization LocalBusiness Corporation ProfessionalService Store Restaurant
    LegalService Attorney VeterinaryCare NailSalon Dentist InsuranceAgency MedicalBusiness
    MedicalClinic Physician Pharmacy Optician RealEstateAgent HealthClub HairSalon BeautySalon
    AutoRepair BicycleStore FurnitureStore ClothingStore Florist Bakery CafeOrCoffeeShop Hotel
    FoodEstablishment HomeAndConstructionBusiness FinancialService AccountingService
""".split())


def _business_identity(node: dict, organization: str, domain: str) -> bool:
    """Require both the site's own URL and a matching business name on the same record."""
    name, url = node.get("name"), node.get("url")
    if not isinstance(name, str) or not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return False
    try:
        if domain_of(url) != domain:
            return False
    except ValueError:
        return False
    listed = re.sub("[^a-z0-9]", "", organization.lower())
    published = re.sub("[^a-z0-9]", "", name.lower())
    return len(listed) >= 8 and published.startswith(listed)


def _structured(nodes: list[Any], organization: str, domain: str, depth: int = 0):
    """Only follow business and staff relationships, never arbitrary authors or reviews."""
    if depth > 6:
        return
    for node in nodes[:100]:
        if not isinstance(node, dict):
            continue
        kind = node.get("@type")
        types = [t for t in (kind if isinstance(kind, list) else [kind]) if isinstance(t, str)]
        person = "Person" in types
        business = not person and bool(_BUSINESS_TYPES.intersection(types))
        if person or business or "ContactPoint" in types:
            matched = business and _business_identity(node, organization, domain)
            name = node.get("name") if person else ""
            title = node.get("jobTitle") if person else ""
            emails = node.get("email", "")
            for email in (emails[:5] if isinstance(emails, list) else [emails]):
                if isinstance(email, str):
                    yield (email.strip().removeprefix("mailto:"), name if isinstance(name, str) else "",
                           title if isinstance(title, str) else "", "Business listing on site" if matched else "Site metadata")
        for key in ("@graph", "contactPoint", "employee", "employees", "founder", "department", "member"):
            if key in node:
                value = node[key]
                yield from _structured(value if isinstance(value, list) else [value], organization, domain, depth + 1)


_NOT_PERSON = re.compile(r"\b(?:contact|us|our|team|staff|about|email|company|office|meet|call|department|service|hiring|vacancy|apply|careers|jobs|position|visit|read|management|services|leadership|welcome|learn|more|story)\b", re.I)
_TITLE_LINE = re.compile(r"[A-Za-z][A-Za-z &+,/-]{1,55}")


_INACTIVE = re.compile(r"\b(?:former|retired|departed|vacant|vacancy|hiring|apply|wanted|opening)\b", re.I)
_SEPARATOR = re.compile(r"\s*(?:[,|:\u2013\u2014]|\s-\s)\s*")


_BIO_NAME = r"(?P<name>[A-Z][a-zA-Z'-]{1,30} [A-Z][a-zA-Z'-]{1,30})"
_BIO_ROLE = r"(?P<role>(?i:co-founder|founder|owner|president|office manager|practice manager|general manager))"
_BIO_EXCLUDE = re.compile(
    r"\b(?:former|retired|departed|previous|late|past|left|died|passed away|review|testimonial|interview\w*|"
    r"visitor|client|customer|vacancy|position|hiring|apply)\b", re.I)
_BIO_PATTERNS = [re.compile(pattern) for pattern in (
    rf"(?:^|[.!?] )(?i:our) {_BIO_ROLE},? {_BIO_NAME}(?=[,.]|$)",
    rf"(?:^|[.!?] ){_BIO_NAME}, {_BIO_ROLE} (?i:of)\b",
    rf"^{_BIO_NAME} is (?:our|the) {_BIO_ROLE}(?=[,.]|$)",
    rf"^(?:Dr\. )?{_BIO_NAME}(?:,? (?:DDS|DMD|DVM|MD|CPA))? / {_BIO_ROLE}$",
    rf"(?:^|, ){_BIO_ROLE} {_BIO_NAME} (?:opened|founded|started|launched|runs|leads)\b",
)]


def _bio(line: str) -> tuple[str, str]:
    if _BIO_EXCLUDE.search(line):
        return "", ""
    for pattern in _BIO_PATTERNS:
        if match := pattern.search(line):
            return match["name"], match["role"].title()
    return "", ""


def _staff(line: str) -> tuple[str, str]:
    """Accept one explicit name/title pair. Keep full titles like Director of Facilities."""
    line = line.lstrip(" \u2013\u2014\ufffd")
    if not _INACTIVE.search(line):
        paired = re.fullmatch(r"\s*([^\W\d_][\w'\-]+ [^\W\d_][\w'\-]+) (?:\(([^()]{1,45})\)|(OWNER|CEO|FOUNDER))", line)
        if paired and all(w[0].isupper() for w in paired[1].split()):
            return paired[1], (paired[2] or paired[3]).strip()
    fields = _SEPARATOR.split(line.strip(" .:;-|"), maxsplit=2)
    if len(fields) != 2 or _INACTIVE.search(line):
        return "", ""
    for name, title in (fields, fields[::-1]):
        if (_NAME.fullmatch(name) and all(part[0].isupper() for part in name.split())
                and _TITLE_LINE.fullmatch(title) and _ROLE.search(title)):
            return name, title
    return "", ""


GENERAL_LOCAL = frozenset({"info", "hello", "contact", "contactus", "office", "admin", "mail", "inquiries", "enquiries",
                           "frontdesk", "reception", "team", "hi", "general", "us", "help", "ask", "questions"})


def email_kind(email: str, name: str = "") -> str:
    """named (a person's address the site pairs with their name), general (info@...), department (sales@, events@...),
    published (another address the business published, often a person's but with no name beside it), or ''."""
    if not email:
        return ""
    local = email.partition("@")[0].partition("+")[0]
    if name:
        return "named"
    if local in GENERAL_LOCAL:
        return "general"
    if local in _SHARED:
        return "department"
    return "published"


def _shared(email: str) -> bool:
    return email.partition("@")[0].partition("+")[0] in _SHARED


def _decode_line(line: str) -> str:
    # Require a standalone address line or explicit email label for spaced @ signs.
    spaced = re.fullmatch(r"(?:email\s*:\s*)?([a-z0-9._%+-]{1,64})\s*@\s*([a-z0-9.-]{1,253})", line, re.I)
    if spaced:
        return "@".join(spaced.groups())
    # Only replace a bare "at" when a domain follows it. Preserve "reach us at user@...".
    # A plain "at" before a URL ("shop anytime at example.org") is not an email.
    dot = r"(?:\[dot\]|\(dot\)| dot )"
    line = re.sub(r" at (?=[a-z0-9-]+\s*" + dot + r"\s*[a-z]{2,}\b)", "@", line, flags=re.I)
    line = re.sub(r"\s*" + dot + r"\s*", ".", line, flags=re.I)
    return re.sub(r"\s*(?:\[at\]|\(at\))\s*", "@", line, flags=re.I)


def _person_heading(heading: str) -> str:
    name = re.sub(r"^Dr\.?\s+", "", heading, flags=re.I)
    return re.sub(r",\s*(?:Esq\.?|CFP|CPA|DDS|DVM|MD|PhD)[\u00ae\ufffd]?$", "", name, flags=re.I)


def _job_heading(text: str) -> str:
    title = text.partition("|")[0].strip()
    if (_TITLE_LINE.fullmatch(title) and _ROLE.search(title)
            and not re.search(r"\b(?:story|message|letter|our|meet|contact|about|see|read|today|welcome)\b", title, re.I)):
        return title
    return ""


def _published(page: Page, organization: str):
    for email, context in page.mail_context.items():
        label = page.mail_lines.get(email, "")
        if not CREDIT_RE.search(context + " " + label) and not INJECTION_RE.search(context + " " + label):
            yield email, "", "", "Email link"
    headings = Counter(block.heading for block in page.blocks)
    linked = defaultdict(set)
    for address, heading in page.emails:
        if heading and address.lower() in page.mail_context:
            linked[heading].add(address.lower())
    for index, block in enumerate(page.blocks):
        if INJECTION_RE.search(block.heading) or CREDIT_RE.search(block.heading):
            continue
        if block.heading and block.lines and (title := _job_heading(block.lines[0])):
            name = _person_heading(block.heading)
            address = ""
            # Only associate an existing, single mailto in an unambiguous staff block.
            # A matching surname alone is insufficient. No address is generated.
            if headings[block.heading] == 1 and len(linked[block.heading]) == 1 and len(block.lines) <= 8:
                email = next(iter(linked[block.heading]))
                local = re.sub(r"[._-]", "", email.partition("@")[0])
                parts = name.lower().split()
                context = page.mail_context[email] + " " + page.mail_lines.get(email, "")
                if (len(parts) == 2 and local.endswith(parts[1]) and local[:-len(parts[1])] in (parts[0], parts[0][0])
                        and _same_org(email, domain_of(page.url)) and _valid(email) and not _shared(email)
                        and not CREDIT_RE.search(context) and not INJECTION_RE.search(context)):
                    address = email
            yield address, name, title, "Staff listing"
        if index and not page.blocks[index - 1].lines and (title := _job_heading(block.heading)):
            yield "", _person_heading(page.blocks[index - 1].heading), title, "Staff listing"
        for line in [block.heading, *block.lines]:
            if not line or len(line) > 4096 or INJECTION_RE.search(line) or CREDIT_RE.search(line):
                continue
            decoded = _decode_line(line)
            addresses = [m.group().removesuffix(".") for m in _ADDRESS.finditer(decoded)]
            prefix = decoded.partition(addresses[0])[0] if addresses else decoded
            name, title = _staff(prefix)
            if not name and not addresses:
                bio_name, bio_title = _bio(line)
                if bio_name:
                    yield "", bio_name, bio_title, "Staff biography"
            if name and title:
                # Explicit association only. A shared mailbox is never a person's direct address.
                if len(addresses) == 1 and not _shared(addresses[0].lower()) and line.startswith(name):
                    if re.fullmatch(r"[\s:|,;\u2013\u2014-]*", decoded.partition(title)[2].partition(addresses[0])[0]):
                        yield addresses[0], name, title, "Staff listing"
                        continue
                yield "", name, title, "Staff listing"
            for email in addresses:
                yield email, "", "", "Page text" if email in line else "Written out on page"
    yield from _structured(page.jsonld, organization, domain_of(page.url))
    yield from _page_data(page)


DATA_EMAIL_LIMIT = 4   # more addresses than this in the page's data is a list of stores or people, not the business


def _page_data(page: Page):
    """2026-12-19 (contact intelligence): a general inbox on the site's own domain that a site builder keeps in the
    page's data (a footer or settings block) rather than in the visible text. Personal looking addresses, other
    domains and pages listing many addresses are left out: only the business's own shared inbox is taken from here."""
    if len(page.data_emails) > DATA_EMAIL_LIMIT:
        return
    domain = domain_of(page.url)
    shown = {address.lower() for address, _ in page.emails}
    for email in page.data_emails:
        local = email.partition("@")[0].partition("+")[0]
        if (email not in shown and _same_org(email, domain) and (local in GENERAL_LOCAL or local in _SHARED)
                and _valid(email)):
            yield email, "", "", "In the page's data"


def _brand_mailbox(email: str, domain: str) -> bool:
    """A free mailbox shown on the site whose name is the site's own name (wrenandmoss@ on wrenandmoss.example).
    Kept for review and marked as another domain; a short name is too common a word to tie it to the business."""
    local, _, host = email.partition("@")
    brand = re.sub(r"[^a-z0-9]", "", domain.lower().partition(".")[0])
    flat = re.sub(r"[^a-z0-9]", "", local)
    rest = flat[len(brand):]
    return (host in FREE_MAILBOX_DOMAINS and len(brand) >= 6 and flat.startswith(brand)
            and (rest.isdigit() or rest in {"", "pdx", "llc", "inc", "co", "shop", "studio", "info", "online"}))


def _linked_inbox(email: str, domain: str, organization: str, page: Page) -> bool:
    context = page.mail_context.get(email)
    if own_mailbox(email, domain, organization, context):
        return True
    # An alternate brand domain must use a distinctive full word from the listing
    # and an explicit business suffix. Never accept a shared prefix by itself.
    host = email.partition("@")[2]
    if context is None or CREDIT_RE.search(context) or PLATFORM_MAIL_RE.search("." + host):
        return False
    first = re.match(r"[a-z]{7,}\b", re.sub(r"[\x27\u2019]", "", organization.lower()))
    if not first or first[0] in {"dentistry", "flowers", "medical", "business", "insurance", "property", "services"}:
        return False
    brand = first[0]
    return (host.count(".") == 1 and domain.startswith(brand) and host.startswith(brand)
            and host.split(".")[0][len(brand):] in {"dds", "dental", "weddings", "events", "floral", "group", "law"})


def _on_record(email: str, domain: str, page: Page) -> bool:
    """For a matching organization record, require an additional signal for another domain."""
    local, host = email.split("@")
    if PLATFORM_MAIL_RE.search("." + host):
        return False
    context = page.mail_context.get(email)
    if context is not None:
        text = context + " " + page.mail_lines.get(email, "")
        return not CREDIT_RE.search(text) and not INJECTION_RE.search(text)
    brand = re.sub("[^a-z0-9]", "", domain.partition(".")[0])
    if host in FREE_MAILBOX_DOMAINS:
        return len(brand) >= 7 and local.startswith(brand[:7])
    alternate = re.sub("[^a-z0-9]", "", host.partition(".")[0])
    return min(len(brand), len(alternate)) >= 9 and (brand.startswith(alternate) or alternate.startswith(brand))


def review(pages: list[Page], organization: str, service: str, *,
           unavailable: Unavailable | None = None) -> dict[str, Any]:
    restricted = any(review_restricted(page.text) for page in pages)
    result = {"pages": len(pages), "restricted": restricted, "contacts": []}
    if restricted:
        return result
    result["unreadable"] = not any(p.text.strip() or p.mail_context or p.phones for p in pages)
    result["form"] = contact_form(pages).get("url", "")
    # Keep phone handling consistent with Leads, including structured numbers and fax exclusion.
    phones = free_details(pages, Candidate(organization, pages[0].url if pages else "", "website")).phones
    result["phone"] = {"number": phones[0].value, "url": phones[0].source_url} if phones else {}
    ranked = {}
    for page in pages:
        domain = domain_of(page.url)
        for email, name, title, method in _published(page, organization):
            if len(ranked) >= 250:
                break
            email = email.lower()
            if email and not _valid(email):
                continue
            if email and not _same_org(email, domain):
                if method == "Email link":
                    if not _linked_inbox(email, domain, organization, page):
                        continue
                elif method in ("Page text", "Written out on page"):
                    if not _brand_mailbox(email, domain):
                        continue
                elif method != "Business listing on site" or not _on_record(email, domain, page):
                    continue
            if not (len(name) <= 80 and _NAME.fullmatch(name) and not _NOT_PERSON.search(name) and not _ROLE.search(name)
                    and all(part[0].isupper() for part in name.split())
                    and len(title) <= 80 and _ROLE.search(title) and not _INACTIVE.search(title)
                    and not INJECTION_RE.search(name + " " + title) and not CREDIT_RE.search(title)):
                name = title = ""
            if not email and not name:
                continue
            if name and _shared(email):
                name = title = ""
            score, reason = _rank(title, service, email)
            key = email or (name.casefold(), title.casefold())
            row = dict(email=email, name=name, title=title, reason=reason, method=method, url=page.url,
                       kind=email_kind(email, name))
            if email and not _same_org(email, domain):
                row["other_domain"] = True
            if key not in ranked or ranked[key][0] < score:
                ranked[key] = (score, row)
    ordered = sorted(ranked.values(), key=lambda pair: (pair[0], bool(pair[1]["email"])), reverse=True)
    if unavailable:
        blocked = unavailable({row["email"] for _, row in ordered if row["email"]})
        ordered = [(score, row) for score, row in ordered if row["email"] not in blocked]
    selected = [row for _, row in ordered[:MAX_CONTACTS]]
    if selected and not any(row["email"] for row in selected):
        fallback = next((row for _, row in ordered if row["email"]), None)
        if fallback:
            selected[-1] = fallback
    if selected or result["form"] or result["phone"]:
        result["unreadable"] = False
    result["contacts"] = selected
    return result


def discover(fetcher: Any, url: str, organization: str, service: str, *,
           unavailable: Unavailable | None = None) -> dict[str, Any]:
    """Read a bounded set of high-value pages. A blocked request still consumes an attempt."""
    if hasattr(fetcher, "limit_total"):
        fetcher.limit_total(15)
    pending = {url: -1}
    seen = set()
    pages = []
    partial = False
    limit = MAX_ATTEMPTS
    for attempt in range(MAX_ATTEMPTS):
        if not pending or attempt >= limit:
            break
        target = min(pending, key=pending.get)
        del pending[target]
        seen.add(target.rstrip("/"))
        try:
            if attempt == 0 and hasattr(fetcher, "outreach_start"):
                got, large = fetcher.outreach_start(target)
                if large:
                    limit = MAX_ATTEMPTS // 2
            else:
                got = fetcher.fetch_page(target)
        except FetchBlocked as exc:
            if not pages:
                raise
            pending = {key: rank for key, rank in pending.items() if key.rstrip("/") not in seen}
            partial = True
            if exc.code == "deadline":
                break
            continue
        seen.add(got.url.rstrip("/"))
        pending = {key: rank for key, rank in pending.items() if key.rstrip("/") not in seen}
        page = parse(got.url, got.html)
        pages.append(page)
        for link in page.links[:500]:
            href = urldefrag(link.href).url
            if len(href) > 2048 or href.rstrip("/") in seen or not fetcher.same_site(href):
                continue
            text = re.sub(r"[_/-]", " ", urlsplit(href).path + " " + link.text[:150])
            if _UNRELATED_LINK.search(text):
                continue
            for rank, pattern in enumerate(_PRIORITY):
                if pattern.search(text):
                    pending[href] = min(rank, pending.get(href, rank))
                    break
    return {**review(pages, organization, service, unavailable=unavailable), "partial": partial or bool(pending)}
