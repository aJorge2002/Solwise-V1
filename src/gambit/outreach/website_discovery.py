"""Find and check a lead's official website (2026-12-19, contact intelligence). Review only.

``lookup`` is local: the regional website index (``GAMBIT_SITES_DB``) and, when the listed website forwarded somewhere,
that redirect. It makes no network request, so a search can call it for every business without a website.
``check`` reads at most ``CHECK_PAGES`` pages of a likely website with the safe site reader (robots.txt, public
addresses, size limits) inside ``CHECK_SECONDS``, and is only called from the user's press (Find website / Verify).

Nothing here changes a lead's website, recipient, drafts or status. ``apply`` returns the values the store writes when
the user presses Use this website or Correct website.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from gambit.discovery import website_index
from gambit.outreach.website_match import Listing, assess, combine, from_redirect, host_of, usable_website, verify

CHECK_PAGES = 3
CHECK_SECONDS = 12
# A listed website that failed this way may have moved: look for another (2026-12-19 benchmark).
REPLACEABLE = frozenset({"off_site", "http_error", "dns_failed", "network_error", "not_html"})
_FOLLOW = re.compile(r"\b(?:contact|about|location|visit|find us|directions|hours)\b", re.I)


def listing_from_candidate(cand: Any) -> Listing:
    return Listing.from_address(cand.name, getattr(cand, "address", "") or "", phone=getattr(cand, "phone", "") or "",
                                website=getattr(cand, "website", "") or "", lat=getattr(cand, "lat", None),
                                lon=getattr(cand, "lon", None))


def listing_from_prospect(prospect: dict[str, Any]) -> Listing:
    details = prospect.get("details") or {}
    saved = (details.get("website_research") or {}).get("listing") or {}
    if saved.get("name"):
        return Listing(**{k: saved.get(k) for k in Listing.__dataclass_fields__ if k in saved})
    phone = next((p.get("value", "") for p in details.get("phones") or [] if isinstance(p, dict)), "")
    address = next((a.get("value", "") for a in details.get("addresses") or [] if isinstance(a, dict)), "")
    return Listing.from_address(prospect.get("organization") or "", address, phone=phone,
                                website=prospect.get("website") or "")


def _listing_dict(listing: Listing) -> dict[str, Any]:
    return {k: getattr(listing, k) for k in Listing.__dataclass_fields__ if getattr(listing, k) not in ("", None)}


def lookup(path: Path | None, listing: Listing, *, taken_hosts: set[str] | frozenset[str] = frozenset(),
           failed: str = "", redirect_target: str = "") -> dict[str, Any]:
    """A finding for a listing without a working website. ``failed``: why the listed website did not open."""
    own = host_of(listing.website)
    finding: dict[str, Any] = {"status": "none", "url": "", "host": "", "evidence": [], "set_aside": [],
                               "reasons": ["no public place record with a website matched"], "source": ""}
    if path is not None:
        try:
            places = website_index.nearby(path, phone=listing.phone, house=listing.house, postcode=listing.postcode,
                                          locality=listing.city, lat=listing.lat, lon=listing.lon)
            finding = assess(listing, places, taken_hosts=taken_hosts, exclude_host=own)
        except LookupError:
            finding = {**finding, "status": "unavailable", "reasons": ["the website index is not available right now"]}
    elif not redirect_target:
        finding = {**finding, "status": "unavailable", "reasons": ["this server has no website index"]}
    if redirect_target and host_of(redirect_target) not in taken_hosts:
        finding = combine(from_redirect(listing, redirect_target), finding)
    return {**finding, "listing": _listing_dict(listing), **({"listing_failed": failed} if failed else {})}


def check(finding: dict[str, Any], listing: Listing, fetcher_factory: Any) -> dict[str, Any]:
    """Read the likely website (homepage, then contact or about pages) and verify it. FetchBlocked is kept as a note."""
    from gambit.outreach.htmlparse import parse
    from gambit.research.safe_fetch import FetchBlocked

    url = finding.get("url") or ""
    if finding.get("status") not in ("likely", "confirmed") or not url:
        return finding
    fetcher = fetcher_factory(url)
    if hasattr(fetcher, "limit_total"):
        fetcher.limit_total(CHECK_SECONDS)
    pages = []
    try:
        got = fetcher.fetch_page(url)
    except FetchBlocked as blocked:
        return {**finding, "fetched": blocked.code,
                "reasons": [r for r in finding.get("reasons", []) if "not been checked" not in r]
                + [f"the website could not be read to check it ({blocked.code.replace('_', ' ')})"]}
    pages.append(parse(got.url, got.html))
    seen = {got.url.rstrip("/"), url.rstrip("/")}
    for link in pages[0].links[:300]:
        if len(pages) >= CHECK_PAGES:
            break
        href = link.href.split("#")[0]
        if href.rstrip("/") in seen or not fetcher.same_site(href) or not _FOLLOW.search(link.text + " " + href):
            continue
        seen.add(href.rstrip("/"))
        try:
            more = fetcher.fetch_page(href)
        except FetchBlocked as blocked:
            if blocked.code == "deadline":
                break
            continue
        pages.append(parse(more.url, more.html))
    return {**verify(finding, listing, pages), "fetched": "ok", "pages_checked": [p.url for p in pages]}


def manual(url: str, listing: Listing) -> dict[str, Any] | str:
    """A website the user typed: a finding to store, or the reason it cannot be used."""
    from gambit.research.safe_fetch import FetchBlocked, check_url

    url = " ".join(str(url or "").split())
    if len(url) > 300:
        return "the address is too long"
    if url and "://" not in url:
        url = "https://" + url
    try:
        check_url(url)
    except FetchBlocked as blocked:
        return blocked.message
    if not usable_website(url, typed=True):
        return "That is a directory, social or booking page. Enter the business's own website."
    return {"status": "corrected", "url": url, "host": host_of(url), "source": "Entered by you",
            "evidence": ["entered by you"], "reasons": [], "set_aside": [], "listing": _listing_dict(listing)}


def apply(prospect: dict[str, Any], finding: dict[str, Any], *, by: str) -> tuple[str, str, dict[str, Any]]:
    """(website, domain, research) for the store when the user chooses a website. The listing's own website is kept."""
    from gambit.outreach.sources import domain_of

    previous = (prospect.get("details") or {}).get("website_research") or {}
    listing_site = previous.get("listing_website", prospect.get("website") or "")
    research = {**finding, "listing_website": listing_site, "applied": by,
                "previous_website": prospect.get("website") or ""}
    return finding["url"], domain_of(finding["url"]), research


def restore(prospect: dict[str, Any]) -> tuple[str, str, dict[str, Any]] | None:
    """Back to the map listing's own website (possibly none)."""
    from gambit.outreach.sources import domain_of

    research = (prospect.get("details") or {}).get("website_research") or {}
    if "listing_website" not in research or not research.get("applied"):
        return None
    site = research["listing_website"] or ""
    kept = {k: v for k, v in research.items() if k not in ("applied", "previous_website")}
    return site, domain_of(site) if site else "", {**kept, "restored": True}


def coverage(prospects: list[dict[str, Any]]) -> dict[str, int]:
    """The run page's "Research so far" line. Skipped leads are left out, and contact research marked stale (read from
    a website the lead no longer uses) does not count. Call it after unavailable addresses are filtered out."""
    out = {"leads": 0, "website": 0, "found": 0, "email": 0, "person": 0, "other": 0}
    for p in prospects:
        if p.get("decision") == "skipped":
            continue
        det = p.get("details") or {}
        site_r, contact_r = det.get("website_research") or {}, det.get("contact_research") or {}
        if contact_r.get("stale"):
            contact_r = {}
        rows = contact_r.get("contacts") or []
        out["leads"] += 1
        out["website"] += bool(p.get("website"))
        out["found"] += site_r.get("status") in ("confirmed", "likely") and not site_r.get("applied")
        emailed = bool(p.get("contact_email")) or any(r.get("email") for r in rows)
        out["email"] += emailed
        out["person"] += any(r.get("name") for r in rows)
        out["other"] += not emailed and bool(det.get("phones") or (det.get("contact_form") or {}).get("url")
                                             or contact_r.get("phone") or contact_r.get("form"))
    return out
