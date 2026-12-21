"""Official-website discovery from public place records (2026-12-19, contact intelligence). Review only.

Statuses, from strongest to weakest:
  confirmed  the place record matched on name and location, and the website itself shows the name and this
             location's phone or street address
  likely     the place record matched on name and at least one location detail; the site is not yet checked, or
             it shows the name but not this location
  ambiguous  more than one website fits, the name is too short to tell, or the site belongs to another business here
  rejected   a record was close but failed a check (another name at the same address, closed, a directory page,
             a parked or taken-over domain, a site without the business's name)
  none       nothing in the public records

Nothing here changes a lead's website or recipient. A finding is stored beside the listing's own website, and only an
explicit press (Use this website / Correct website) changes the website a lead is read from.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlsplit

from gambit.discovery.website_index import LICENSE_NOTE, SOURCE, key, phone10, street_key

STATUSES = ("confirmed", "likely", "ambiguous", "rejected", "none")
_NOT_OFFICIAL = (
    "facebook.com", "instagram.com", "x.com", "twitter.com", "yelp.com", "linktr.ee", "google.com", "goo.gl",
    "linkedin.com", "square.site", "mapquest.com", "yellowpages.com", "tripadvisor.com", "foursquare.com",
    "bbb.org", "nextdoor.com", "tiktok.com", "youtube.com", "pinterest.com", "doordash.com", "ubereats.com",
    "grubhub.com", "opentable.com", "booksy.com", "vagaro.com", "schedulicity.com", "styleseat.com", "zocdoc.com",
    "healthgrades.com", "superpages.com", "manta.com", "chamberofcommerce.com", "angi.com", "thumbtack.com",
    "houzz.com", "zillow.com", "realtor.com", "wix.com", "business.site", "godaddysites.com", "toasttab.com",
    "order.online", "allmenus.com", "menupages.com", "seamless.com", "postmates.com", "expedia.com", "booking.com",
    "hotels.com", "kayak.com", "apple.com", "bing.com", "waze.com",
    # domain sale and parking services: a listed site that forwards here has lapsed
    "hugedomains.com", "dan.com", "sedo.com", "afternic.com", "godaddy.com", "bodis.com", "parkingcrew.net",
    "above.com", "undeveloped.com", "squadhelp.com", "atom.com",
)
_LEGAL = {"inc", "llc", "ltd", "co", "corp", "company", "pc", "pllc", "lp", "llp", "the", "and", "of"}
_GENERIC = {"salon", "spa", "nails", "cafe", "coffee", "restaurant", "bar", "grill", "dental", "dentistry", "clinic",
            "hotel", "inn", "pharmacy", "florist", "floral", "flowers", "bakery", "fitness", "gym", "auto", "repair",
            "insurance", "law", "office", "group", "center", "centre", "shop", "store", "studio", "hair", "beauty",
            "furniture", "eyewear", "optical", "vision", "veterinary", "vet", "hospital", "animal", "realty",
            "real", "estate", "medical", "health", "care", "portland", "oregon", "pdx", "services", "service"}
_LOCATION_PATH = re.compile(r"/(?:locations?|stores?|ll|offices?|branches|find-a-|clinics?|hotels?)(?:/|-|$)", re.I)
# review (2026-12-19): words a real business can carry ("Casino Pizza", a Ford Escort dealer) are weak signals: they count
# only outside the business's own name, and only two different signals mark a site as taken over
_WEAK_SPAM = re.compile(r"\b(casino|betting|escort)\b", re.I)
_TAKEN_OVER = re.compile(
    r"\b(?:baccarat|slot (?:games?|machines?)|online gambling|viagra|cialis|porn|"
    r"domain (?:is )?for sale|buy this domain|this domain (?:may be|is) for sale|parked (?:free|domain)|"
    r"hugedomains|dan\.com|sedo|togel|prediksi|judi online|slot gacor|situs slot)\b", re.I)
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


@dataclass(frozen=True)
class Listing:
    """What the map listing says about the business. Every field is optional except the name."""
    name: str
    phone: str = ""
    house: str = ""
    street: str = ""
    city: str = ""
    postcode: str = ""
    lat: float | None = None
    lon: float | None = None
    website: str = ""   # the listing's own website, kept apart from anything found here

    @classmethod
    def from_tags(cls, tags: dict[str, Any], lat: float | None = None, lon: float | None = None) -> Listing:
        def t(*keys: str) -> str:
            return next((str(tags[k]).strip() for k in keys if str(tags.get(k) or "").strip()), "")
        return cls(t("name"), t("phone", "contact:phone"), t("addr:housenumber"), t("addr:street"), t("addr:city"),
                   t("addr:postcode"), lat, lon, t("website", "contact:website", "url"))

    @classmethod
    def from_address(cls, name: str, address: str, *, phone: str = "", website: str = "",
                     lat: float | None = None, lon: float | None = None) -> Listing:
        """From the one-line address the map search shows: "12 SE Main St, Portland, OR 97214"."""
        parts = [p.strip() for p in (address or "").split(",")]
        first = parts[0] if parts else ""
        m = re.match(r"(\d[\w-]*)\s+(.+)", first)
        house, street = (m.group(1), m.group(2)) if m else ("", "")
        city = parts[1] if len(parts) > 2 else ""
        zipm = re.search(r"\b(\d{5})(?:-\d{4})?\b", parts[-1] if len(parts) > 1 else "")
        return cls(name, phone, house, street, city, zipm.group(1) if zipm else "", lat, lon, website)


def host_of(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


# Site builders host many small businesses' own sites (shop.square.site): never suggested automatically, but the owner
# may type one (review, 2026-12-19).
_SITE_BUILDERS = ("square.site", "wix.com", "business.site", "godaddysites.com")


def usable_website(url: str, *, typed: bool = False) -> bool:
    """A public http(s) address that could be a business's own site, not a directory, social or booking page.
    ``typed``: the owner entered it, so a site builder's address is accepted."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"} or not host or "." not in host or parts.username or parts.password:
        return False
    skip = _SITE_BUILDERS if typed else ()
    return not any((host == h or host.endswith("." + h)) and h not in skip for h in _NOT_OFFICIAL)


def _tokens(name: str) -> list[str]:
    text = re.sub(r"['\u2019]s\b", "s", (name or "").lower()).replace("&", " and ").replace("+", " plus ")   # A+ is A Plus
    # Directory listings and website titles often differ only in Latin accents.
    text = "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.combining(ch))
    text = text.replace("orthopaed", "orthoped")   # British and American spellings (from Codex's place_match)
    return [w for w in re.findall(r"[a-z0-9]+", text) if w not in _LEGAL]


def name_score(a: str, b: str) -> float:
    """1.0 for the same name, about 0.9 when one name's words are all in the other, else a character ratio."""
    if not _CJK.search(a) and _CJK.search(b):   # a record that adds the name in another script: compare the Latin part
        b = _CJK.sub(" ", b)
    elif not _CJK.search(b) and _CJK.search(a):
        a = _CJK.sub(" ", a)
    ta, tb = _tokens(a), _tokens(b)
    ka, kb = "".join(ta), "".join(tb)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    short, long_ = (ta, tb) if len(ka) <= len(kb) else (tb, ta)
    if len("".join(short)) >= 6 and len(short) >= 1 and set(short) <= set(long_):
        return 0.9 if any(w not in _GENERIC for w in short) else 0.75
    return round(SequenceMatcher(None, ka, kb).ratio(), 3)


def distinctive(name: str) -> str:
    """The part of a name that identifies the business (generic trade words removed)."""
    words = [w for w in _tokens(name) if w not in _GENERIC]
    return "".join(words) or "".join(_tokens(name))


def _metres(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    r = 6_371_000
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def _address_match(listing: Listing, place: dict[str, Any]) -> bool:
    if not (listing.house and listing.street):
        return False
    prefix = street_key(listing.house + " " + listing.street)
    for a in place.get("addresses") or []:
        line = street_key(a.get("freeform"))
        if not (line == prefix or line.startswith(prefix + " ste ") or line.startswith(prefix + " ")):
            continue
        if listing.postcode and a.get("postcode"):
            if listing.postcode[:5] == a["postcode"][:5]:
                return True
        elif listing.city and key(listing.city) == key(a.get("locality")):
            return True
    return False


def _judge(listing: Listing, place: dict[str, Any]) -> tuple[str, list[str]]:
    """('likely' | 'ambiguous' | 'rejected', notes) for one place record."""
    names = [place.get("name") or "", *(place.get("other_names") or [])]
    score = max(name_score(listing.name, n) for n in names)
    notes = []
    if str(place.get("operating_status") or "").lower() in {"permanently_closed", "temporarily_closed", "closed"}:
        return "rejected", ["the place record says this business is closed"]
    phone = bool(phone10(listing.phone)) and phone10(listing.phone) in {phone10(p) for p in place.get("phones") or []}
    address = _address_match(listing, place)
    far = near = False
    if None not in (listing.lat, listing.lon, place.get("lat"), place.get("lon")):
        metres = _metres(listing.lat, listing.lon, place["lat"], place["lon"])
        near, far = metres <= 60, metres > 1000
    if score < 0.82:
        # A neighbour in the same building is not evidence either way. A shared phone number is worth naming: it is
        # how former tenants, answering services and unrelated companies get attached to the wrong business.
        if phone:
            return "rejected", [f"another business ({place.get('name')}) uses this phone number"]
        return "unrelated", []
    location = int(phone) + int(address) + int(near and not address)
    if phone:
        notes.append("same phone number")
    if address:
        notes.append("same street address")
    elif near:
        notes.append("within 60 m of the map listing")
    if location == 0:
        return "rejected", ["the name matches but no location detail does"]
    if far and not address:
        return "ambiguous", notes + ["the place record is more than 1 km from the map listing"]
    if len(distinctive(listing.name)) < 5 and location < 2:
        return "ambiguous", notes + ["the name is too short or common to tell from one detail"]
    if score < 0.9 and location < 2:
        return "ambiguous", notes + ["the names are close but not the same"]
    notes.insert(0, "same name" if score == 1.0 else "similar name")
    return "likely", notes


def assess(listing: Listing, places: list[dict[str, Any]], *, taken_hosts: set[str] | frozenset[str] = frozenset(),
           exclude_host: str = "") -> dict[str, Any]:
    """The best website finding for one listing, with the evidence for it and why other records were set aside.
    ``taken_hosts``: websites that belong to other businesses in the same search. ``exclude_host``: the listing's own
    website, when it failed and alternatives are wanted."""
    accepted: dict[str, dict[str, Any]] = {}
    hosts_by_address: dict[str, set[str]] = {}
    set_aside: list[dict[str, str]] = []
    for place in places:
        for url in (place.get("websites") or [])[:3]:
            host = host_of(url)
            if host:
                hosts_by_address.setdefault(host, set()).add(street_key((place.get("addresses") or [{}])[0].get("freeform")))
    for place in places:
        verdict, notes = _judge(listing, place)
        if verdict == "unrelated":
            continue
        for url in (place.get("websites") or [])[:3]:
            host = host_of(url)
            if not host or host == exclude_host:
                continue
            if not usable_website(url):
                set_aside.append({"host": host, "reason": "a directory or social page, not the business's own site"})
                continue
            if verdict != "likely":
                set_aside.append({"host": host, "reason": "; ".join(notes), "status": verdict})
                continue
            if host in taken_hosts:
                set_aside.append({"host": host, "reason": "this website belongs to another business in this search",
                                  "status": "ambiguous"})
                continue
            chain = bool(place.get("brand") and key(place["brand"]) != key(listing.name)) or bool(
                _LOCATION_PATH.search(urlsplit(url).path or "")) or len(hosts_by_address.get(host, ())) > 1
            item = accepted.setdefault(host, {"url": url, "host": host, "source_id": place.get("id") or "",
                                              "place_name": place.get("name") or "", "evidence": [], "chain": False,
                                              "category": place.get("category") or ""})
            item["evidence"] += [n for n in notes if n not in item["evidence"]]
            item["chain"] = item["chain"] or chain
    base = {"source": SOURCE, "license": LICENSE_NOTE, "listing_website": listing.website,
            "set_aside": set_aside[:6]}
    if not accepted:
        status = "rejected" if set_aside else "none"
        if set_aside and all(x.get("status") == "ambiguous" for x in set_aside if x.get("status")) and any(
                x.get("status") == "ambiguous" for x in set_aside):
            status = "ambiguous"
        return {**base, "status": status, "url": "", "host": "", "evidence": [],
                "reasons": [x["reason"] for x in set_aside[:3]] or ["no public place record with a website matched"]}
    if len(accepted) > 1:
        # One site carrying the business's own name beats the others (a hotel and its tea room's site, say).
        named = [h for h in accepted if len(distinctive(listing.name)) >= 6 and distinctive(listing.name) in key(h)]
        if len(named) == 1:
            others = [h for h in accepted if h != named[0]]
            set_aside += [{"host": h, "reason": f"also listed here, but {named[0]} carries the business name",
                           "status": "ambiguous"} for h in others]
            accepted = {named[0]: accepted[named[0]]}
            base["set_aside"] = set_aside[:6]
    if len(accepted) > 1:
        return {**base, "status": "ambiguous", "url": "", "host": "", "evidence": [],
                "options": [{"url": v["url"], "host": h, "evidence": v["evidence"]} for h, v in list(accepted.items())[:4]],
                "reasons": ["more than one website matches this business"]}
    item = next(iter(accepted.values()))
    reasons = ["a chain or multi-location website: check it is this location"] if item["chain"] else []
    return {**base, "status": "likely", **item, "reasons": reasons + ["the website itself has not been checked yet"]}


_PHONE_TEXT = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\d)")


def _location_on_pages(listing: Listing, pages: list[Any]) -> str:
    """The listing's phone (a written phone number or a tel: link, never digits run together across text) or its
    street address on one line: the house number, then the street within two words ("5 stars ... Broadway" is not)."""
    want_phone = phone10(listing.phone)
    street_words = [w for w in street_key(listing.street).split() if len(w) > 2 and w not in
                    {"ave", "st", "rd", "blvd", "dr", "hwy", "ln", "ct", "pl", "pkwy", "way", "ste"}]
    pattern = (re.compile(rf"\b{re.escape(listing.house.lower())}\s+(?:[a-z0-9]+\s+){{0,2}}{re.escape(street_words[0])}\b")
               if listing.house and street_words else None)
    for page in pages:
        text = page.text[:60_000]
        if want_phone:
            shown = {phone10(p) for p in getattr(page, "phones", [])[:20]} | {phone10(m) for m in _PHONE_TEXT.findall(text)}
            if want_phone in shown:
                return "the site shows the listing's phone number"
        if pattern and any(pattern.search(street_key(line)) for line in text.splitlines()):
            return "the site shows the listing's street address"
    return ""


def _words_show(name: str, text: str) -> bool:
    """``name`` (letters and digits only) spelled by whole consecutive words of ``text``: "fernhillbakery" in
    "Fernhill Bakery" or "fernhillbakery.test", never "nova" inside "Innovation"."""
    words = re.findall(r"[a-z0-9]+", text.lower().replace("+", " plus "))   # 2026-12-19: "A+" and "A Plus" alike
    for i, word in enumerate(words):
        if not name.startswith(word):
            continue
        joined = ""
        for nxt in words[i:i + 8]:
            joined += nxt
            if joined == name:
                return True
            if not name.startswith(joined):
                break
    return False


def verify(finding: dict[str, Any], listing: Listing, pages: list[Any]) -> dict[str, Any]:
    """Check a likely website against what its own pages show. Returns a new finding."""
    out = {**finding, "reasons": [r for r in finding.get("reasons", []) if "not been checked" not in r]}
    if finding.get("status") not in {"likely", "confirmed"} or not pages:
        return out
    first = pages[0]
    landed = host_of(first.url)
    if landed and landed != finding.get("host"):
        if not usable_website(first.url):
            return {**out, "status": "rejected", "reasons": [f"the website redirects to {landed}, a directory or social page"]}
        out["redirected_to"] = landed
    title = first.title or ""
    headings = " ".join(b.heading for p in pages[:2] for b in p.blocks[:20])
    body = " ".join(p.text[:20_000] for p in pages)
    sample = title + " " + body[:3000]
    own = set(_tokens(listing.name))
    weak = {w.lower() for w in _WEAK_SPAM.findall(sample)} - own
    weak_title = {w.lower() for w in _WEAK_SPAM.findall(title)} - own
    # a CJK title is a takeover only when it does not also carry the business's Latin name ("Lucky Noodle 幸运面馆" is fine)
    cjk_title = _CJK.search(title) and not _CJK.search(listing.name) and not _words_show(key(listing.name), title)
    if _TAKEN_OVER.search(sample) or len(weak) >= 2 or weak_title or cjk_title:
        return {**out, "status": "rejected", "reasons": ["the website appears parked, for sale or taken over by unrelated content"]}
    if len(body.strip()) < 200:
        # an empty script shell or a holding page says nothing either way
        return {**out, "reasons": out["reasons"] + ["the website returned too little readable content to check"]}
    core = distinctive(listing.name)
    names = {core, key(listing.name), distinctive(finding.get("place_name") or "")} - {""}
    lead = next((w for w in _tokens(listing.name) if w not in _GENERIC), "")
    place = _location_on_pages(listing, pages)

    def shows(text: str) -> bool:
        if any(_words_show(n, text) for n in names if len(n) >= 4):
            return True
        # "Tamar Cafe" for "Tamar Ethiopian Cafe": the leading distinctive word, only with this location on the site
        return bool(place and len(lead) >= 5 and re.search(rf"\b{re.escape(lead)}\b", text.lower()))
    branded = shows(title) or shows(headings)
    mentioned = branded or shows(body)
    if not mentioned:
        return {**out, "status": "rejected", "reasons": ["the website does not show the business's name"]}
    out["checks"] = [c for c in ("the site's title or headings show the business name" if branded else
                                 "the site's text mentions the business name", place) if c]
    # review (2026-12-19): a directory page shows a business's name and phone too, so confirmed also needs the
    # website's own address to carry the name, or the business's listed website to forward to it
    own_host = (any(_words_show(n, finding.get("host", "").replace(".", " ").replace("-", " ")) or (len(n) >= 5 and n in key(finding.get("host", "")))
                    for n in names if len(n) >= 4)
                or (len(lead) >= 5 and lead in key(finding.get("host", "")))
                # review (2026-12-19): an expired listed domain can forward to a roundup page that names the business;
                # the forward proves ownership only when the landed page's title carries the name
                or ("the listed website forwards here" in finding.get("evidence", []) and shows(title)))
    if place and (branded or len(core) >= 6) and own_host:
        return {**out, "status": "confirmed"}
    if place and (branded or len(core) >= 6):
        return {**out, "status": "likely",
                "reasons": out["reasons"] + ["the website's address does not carry the business name: check it is "
                                             "the business's own site, not a listing about it"]}
    return {**out, "status": "likely",
            "reasons": out["reasons"] + ["the pages read do not show this location's phone or street address"]}


def from_redirect(listing: Listing, target: str) -> dict[str, Any]:
    """The listing's own website forwards to ``target``: ownership evidence, still to be checked on the site."""
    parts = urlsplit(target)
    if parts.path.lower().endswith("/robots.txt"):   # the redirect was seen while reading robots.txt
        target = f"{parts.scheme}://{parts.netloc}/"
    host = host_of(target)
    base = {"source": "The listed website's redirect", "license": "", "listing_website": listing.website,
            "set_aside": [], "evidence": [], "url": "", "host": ""}
    if not host or not usable_website(target):
        return {**base, "status": "rejected", "reasons": ["the listed website forwards to a directory or social page"]}
    return {**base, "status": "likely", "url": target, "host": host, "source_id": "", "place_name": "",
            "evidence": ["the listed website forwards here"], "chain": bool(_LOCATION_PATH.search(urlsplit(target).path or "")),
            "reasons": ["the website itself has not been checked yet"]}


def combine(redirect: dict[str, Any] | None, found: dict[str, Any]) -> dict[str, Any]:
    """A redirect from the business's own domain outranks a place record; agreement adds the record's evidence."""
    if not redirect or redirect.get("status") != "likely":
        return found
    if found.get("status") == "likely" and found.get("host") == redirect["host"]:
        return {**found, "source": f"{redirect['source']} and {found['source']}",
                "evidence": redirect["evidence"] + [e for e in found["evidence"] if e not in redirect["evidence"]]}
    out = dict(redirect)
    if found.get("host"):
        out["set_aside"] = [{"host": found["host"], "reason": "a place record names another website; the listed site "
                                                              "forwards elsewhere", "status": "ambiguous"}]
    return out
