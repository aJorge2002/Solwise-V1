"""Analyst-confirmed business websites.

OpenStreetMap often has no website for a business that does have one, so a missing website
field only means "not listed there". This module lets the analyst add or confirm a website for a
saved business while keeping the two sources apart:

* the OpenStreetMap observation in SQLite is never changed
* the confirmed website is a small JSON file per business in a ``websites`` folder beside the
  database (no schema change), with who confirmed it, when, how its identity was checked, and
  what it replaced
* the web layer shows the confirmed website in place of the OpenStreetMap one, labelled as such

Rules: the address passes the same URL-safety checks as research; the candidate's homepage is
read once and compared with the saved name and place (see identity.py); a different address
never replaces an existing one unless the analyst explicitly says so; and an address already
used by another saved business is refused so that similar businesses are not merged by accident.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from gambit.discovery.service import BusinessRow

from . import identity, store
from .safe_fetch import FetchBlocked, SiteFetcher, check_url

SCHEMA = "gambit.confirmed_website.v1"
RECORD_VERSION = 1
SOURCE = "analyst_confirmed"
MAX_URL_CHARS = 300
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
METHODS = {
    "verified_by_gambit": "Verified",
    "partially_corroborated": "Partially corroborated",
    "analyst_attested": "Analyst-attested",
}
_REQUIRED = ("record_version", "schema", "business_id", "url", "host", "source", "confirmed_at", "identity", "history")

# Pages that describe a business but are not its own website.
NOT_OFFICIAL_SITES = (
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "tiktok.com",
    "youtube.com", "youtu.be", "pinterest.com", "yelp.com", "google.com", "g.page", "goo.gl",
    "tripadvisor.com", "linktr.ee", "yellowpages.com", "mapquest.com", "bing.com", "openstreetmap.org",
)
# The address could not be used at all (unsafe or points elsewhere): it can never be saved.
HARD_BLOCKS = frozenset({"unsafe_url", "blocked_network", "dns_failed", "off_site", "too_many_redirects"})


class WebsiteError(Exception):
    """The address cannot be used. ``message`` is safe to show."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def websites_dir_for(db_path: str | os.PathLike[str]) -> Path:
    return Path(db_path).parent / "websites"


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").rstrip(".").lower()


def _bare(host: str) -> str:
    return host[4:] if host.startswith("www.") else host


def same_address(a: str | None, b: str | None) -> bool:
    """True when two addresses are the same site and page (www., scheme and trailing slash ignored)."""
    if not a or not b:
        return False
    pa, pb = urlsplit(a), urlsplit(b)
    return _bare(host_of(a)) == _bare(host_of(b)) and (pa.path or "/").rstrip("/") == (pb.path or "/").rstrip("/")


def normalize_website_url(raw: str | None) -> str:
    """Tidy and validate an address with the research safety rules. Raises WebsiteError."""
    value = (raw or "").strip()
    if not value or len(value) > MAX_URL_CHARS or any(ch.isspace() for ch in value):
        raise WebsiteError("invalid_url", "Enter one web address, for example https://example.com/")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = check_url(value)
    except FetchBlocked as error:
        raise WebsiteError(error.code, error.message) from None
    host = host_of(value)
    if any(host == d or host.endswith("." + d) for d in NOT_OFFICIAL_SITES):
        raise WebsiteError(
            "not_official_site",
            "That is a social-media, map or directory page. Enter the business's own website instead.",
        )
    default_port = 443 if parts.scheme == "https" else 80
    netloc = host if parts.port in (None, default_port) else f"{host}:{parts.port}"
    return f"{parts.scheme}://{netloc}{parts.path or '/'}"


# -- storage --------------------------------------------------------------------------------


def _path(business_id: str, directory: str | os.PathLike[str]) -> Path:
    return store.report_path(business_id, directory)


def validate_record(data: Any, business_id: str | None = None) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or data.get("record_version") != RECORD_VERSION:
        raise store.ReportError("The confirmed-website file is from a different version of Solwise")
    if any(key not in data for key in _REQUIRED) or not isinstance(data["history"], list):
        raise store.ReportError("The confirmed-website file is incomplete.")
    if business_id is not None and data["business_id"] != business_id:
        raise store.ReportError("The confirmed-website file belongs to a different business.")
    if not isinstance(data["identity"], dict) or data["identity"].get("method") not in METHODS:
        raise store.ReportError("The confirmed-website file has an unknown verification status.")
    try:
        if normalize_website_url(data["url"]) != data["url"] or data["source"] != SOURCE:
            raise WebsiteError("invalid_url", "")
    except WebsiteError:
        raise store.ReportError("The confirmed website address in the file is not valid.") from None
    return data


def load_confirmed(business_id: str, directory: str | os.PathLike[str]) -> dict[str, Any] | None:
    """The analyst-confirmed website record for a business, or None. Raises ReportError if unusable."""
    path = _path(business_id, directory)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise store.ReportError("The confirmed-website file could not be read.") from None
    return validate_record(data, business_id)


def save_confirmed(record: dict[str, Any], directory: str | os.PathLike[str]) -> Path:
    validate_record(record)
    path = _path(record["business_id"], directory)
    store.atomic_write_text(path, json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def confirmed_ids(directory: str | os.PathLike[str]) -> tuple[str, ...]:
    """Ids that have a confirmed-website file (cheap: file names only)."""
    folder = Path(directory)
    if not folder.is_dir():
        return ()
    return tuple(sorted(p.stem for p in folder.glob("*.json") if _ID.fullmatch(p.stem)))


def apply_confirmed(rows: Iterable[BusinessRow], directory: str | os.PathLike[str]) -> None:
    """Show each business's confirmed website, labelled as analyst-confirmed, in place of the
    OpenStreetMap one. Unusable files are ignored (the OpenStreetMap value stays)."""
    known = set(confirmed_ids(directory))
    for row in rows:
        if row.business_id and row.business_id in known:
            try:
                record = load_confirmed(row.business_id, directory)
            except store.ReportError:
                continue
            if record:
                row.website_url = record["url"]
                row.website_source = SOURCE
                row.website_verification = record["identity"]["method"]
                row.domain = record["host"]


def find_domain_owner(
    conn: sqlite3.Connection, directory: str | os.PathLike[str], url: str, exclude_id: str
) -> dict[str, str] | None:
    """Another saved business that already uses this site, if any."""
    bare = _bare(host_of(url))
    row = conn.execute(
        "SELECT id, name FROM businesses WHERE id != ? AND lower(primary_domain) IN (?, ?) LIMIT 1",
        (exclude_id, bare, "www." + bare),
    ).fetchone()
    if row:
        return {"business_id": row[0], "name": row[1]}
    for other in confirmed_ids(directory):
        if other == exclude_id:
            continue
        try:
            record = load_confirmed(other, directory)
        except store.ReportError:
            continue
        if record and _bare(record["host"]) == bare:
            named = conn.execute("SELECT name FROM businesses WHERE id = ?", (other,)).fetchone()
            return {"business_id": other, "name": named[0] if named else other}
    return None


# -- confirming -----------------------------------------------------------------------------


@dataclass
class ConfirmOutcome:
    """What happened. ``status`` is one of:

    saved              the website is now confirmed (verified, partially corroborated or attested)
    needs_replace      a different website is already set; nothing was fetched or changed
    needs_attestation  identity could not be verified automatically; nothing was saved
    domain_in_use      another saved business already uses this site; nothing was saved
    """

    status: str
    url: str
    current: dict[str, str] | None = None  # {"url", "source"} of the website already set
    owner: dict[str, str] | None = None
    identity: identity.IdentityResult | None = None
    record: dict[str, Any] | None = None
    message: str = ""
    notes: list[str] = field(default_factory=list)


def current_website(
    business: BusinessRow,
    directory: str | os.PathLike[str],
    discovery_directory: str | os.PathLike[str] | None = None,
) -> dict[str, str] | None:
    """The website now in effect for a business and where it came from (database row not overlaid).

    Order: analyst-confirmed, then OpenStreetMap, then one selected by a website search."""
    try:
        record = load_confirmed(business.business_id or "", directory) if business.business_id else None
    except store.ReportError:
        record = None
    if record:
        return {"url": record["url"], "source": SOURCE}
    if business.website_url:
        return {"url": business.website_url, "source": "openstreetmap"}
    if discovery_directory is not None and business.business_id:
        from . import discovery  # imported here: discovery itself imports this module

        try:
            found = discovery.load_discovery(business.business_id, discovery_directory)
        except store.ReportError:
            found = None
        if found and found["outcome"] == "selected":
            return {"url": found["selected_url"], "source": discovery.SOURCE}
    return None


def confirm_website(
    conn: sqlite3.Connection,
    business: BusinessRow,
    raw_url: str,
    *,
    directory: str | os.PathLike[str],
    fetcher_factory: Callable[[str], SiteFetcher],
    attest: bool = False,
    replace: bool = False,
    discovery_directory: str | os.PathLike[str] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> ConfirmOutcome:
    """Verify and save a website for a business. ``business`` is the plain database row.

    Raises WebsiteError for an address that can never be used (invalid, unsafe, a social page,
    redirecting elsewhere). The candidate's homepage is read at most once, and only after the
    cheap checks (replacement, other owners) have passed."""
    if not business.business_id:
        raise WebsiteError("not_saved", "Only saved businesses can have a website confirmed.")
    url = normalize_website_url(raw_url)
    current = current_website(business, directory, discovery_directory)
    outcome = ConfirmOutcome(status="", url=url, current=current)

    if current and not same_address(current["url"], url) and not replace:
        outcome.status = "needs_replace"
        outcome.message = "A different website is already set for this business. Nothing was changed."
        return outcome

    owner = find_domain_owner(conn, directory, url, business.business_id)
    if owner:
        outcome.status, outcome.owner = "domain_in_use", owner
        outcome.message = (
            f"This website is already used by another saved business ({owner['name']}). "
            "Nothing was saved, so that similar businesses are not merged without a review."
        )
        return outcome

    try:
        result = identity.check_candidate(
            fetcher_factory(url), url, name=business.name, location=business.location,
            lat=business.lat, lon=business.lon,
            independent_source=business.website_source == "openstreetmap" and same_address(business.website_url, url),
        )
    except FetchBlocked as error:
        if error.code in HARD_BLOCKS:
            raise WebsiteError(error.code, error.message) from None
        result = identity.IdentityResult(checked=False, reasons=[error.message])
    outcome.identity = result

    if result.level == "unverified" and not attest:
        outcome.status = "needs_attestation"
        outcome.message = (
            "Solwise could not confirm that this website belongs to this business, so nothing was saved."
            if result.checked
            else "Solwise could not read this website, so it could not check whether it belongs to this business."
        )
        return outcome

    method = {"verified": "verified_by_gambit", "partial": "partially_corroborated"}.get(result.level, "analyst_attested")
    record = {
        "record_version": RECORD_VERSION,
        "schema": SCHEMA,
        "business_id": business.business_id,
        "business_name": business.name,
        "url": url,
        "host": host_of(url),
        "source": SOURCE,
        "confirmed_at": now().astimezone(timezone.utc).isoformat(timespec="seconds"),
        "identity": {
            "method": method,
            "checked": result.checked,
            "level": result.level,
            "page_url": result.page_url,
            "name_match": result.name_match,
            "locality": result.locality,
            "evidence": result.evidence,
            "missing": result.missing,
            "reasons": result.reasons,
        },
        "replaces": None if not current or same_address(current["url"], url) else current,
        "history": [],
    }
    try:
        previous = load_confirmed(business.business_id, directory)
    except store.ReportError:
        previous = None
    if previous:
        record["history"] = [*previous["history"], {k: v for k, v in previous.items() if k != "history"}][-10:]
    save_confirmed(record, directory)
    outcome.status, outcome.record = "saved", record
    outcome.message = {
        "verified_by_gambit": "Website verified: its name matches and so does something specific to this location.",
        "partially_corroborated": "Website saved as partially corroborated: the name and city match, but nothing yet "
        "ties it to this exact location. See what is missing below.",
        "analyst_attested": "Website saved on your confirmation. Solwise could not verify it automatically.",
    }[method]
    return outcome
