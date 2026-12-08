"""Build one free client report: real local businesses of a kind, read from their own pages, with the gaps the visitor
can fix (2026-11-28, owner).

The same evidence rules as Leads: candidates come from the Leads source (OpenStreetMap live, fixtures in demo mode); each
business's own homepage plus at most one linked page is read with the safe fetcher; gaps come only from
``outreach.needs`` (what was seen, never a model's guess). No paid AI, no Google. Bounded by count and time.

The market part (what was found and read) does not depend on what the visitor sells, so it is cached by place and kind;
``fits`` (which gaps the visitor can sell) is worked out again for each report from the saved gap keys."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any

from gambit.outreach import needs as lead_needs
from gambit.outreach.sources import Candidate, collect_pages, dedupe, has_site
from gambit.research.safe_fetch import FetchBlocked

from gambit.leadreport.form import ReportInputs

log = logging.getLogger(__name__)

MAX_WITH_SITE = 14
MAX_WITHOUT_SITE = 6
PAGES_PER_SITE = 2
WORKERS = 4
DEADLINE_SECONDS = 30.0
MAP_FALLBACK = "https://www.openstreetmap.org"

# Each gap as the report states it: what we saw (never more than that), and the Solwise feature that sells or delivers
# the fix (every one true in the code). 2026-11-28: worded as observations after a live check found a business whose contact
# page sits on another domain (not read), so "phone call only" would have overclaimed.
FIXES: dict[str, tuple[str, str]] = {
    "no_website": ("No website listed", "Check first, then sell them a site. Solwise answers and books for it."),
    "site_down": ("Website down", "Sell the fix, then keep them with answering and booking."),
    "not_secure": ("Not secure", "An easy first job that opens the door."),
    "not_mobile": ("Not built for phones", "A phone friendly site, with tap to call and booking."),
    "no_booking": ("No online booking", "Solwise booking pages and forms, on their site in minutes."),
    "no_chat": ("No chat", "Solwise website chat, with AI replies day and night."),
    "no_contact_online": ("No email or form seen", "AI receptionist and missed call text back, so no lead is lost."),
}
SEEN: dict[str, str] = {
    "no_website": "No website on their map listing. If they really have none, they need one.",
    "site_down": "Their website did not open when we tried today.",
    "not_secure": "Their site opens without https, so browsers warn visitors.",
    "not_mobile": "Their homepage is not set up for phone screens.",
    "no_booking": "We saw no way to book or ask for a quote online.",
    "no_chat": "We saw no chat or text us box on their site.",
    "no_contact_online": "We saw no email address or contact form on the pages we read.",
}
TILE_ORDER = ("no_website", "no_booking", "no_chat", "no_contact_online", "not_mobile", "not_secure", "site_down")
# Which gap leads a lead card: the ones that turn into monthly income first (a site plus answering and booking, then
# answering, booking and chat), the one off fixes last.
PRIORITY = ("no_website", "site_down", "no_booking", "no_contact_online", "no_chat", "not_mobile", "not_secure")


def _check_one(cand: Candidate, fetcher_factory: Callable[[str], Any]) -> dict[str, Any]:
    """One business with a website: read it, and note what is missing. Never raises."""
    row = {"name": cand.name, "website": cand.website, "phone": cand.phone, "address": cand.address, "read": False,
           "needs": []}
    try:
        pages = collect_pages(fetcher_factory(cand.website), cand.website, max_pages=PAGES_PER_SITE)
    except FetchBlocked as blocked:
        found = lead_needs.broken_site_needs(cand.website, blocked.code, str(blocked), "")
        row["needs"] = [{"key": n.key, "gap": n.gap, "source_url": n.source_url} for n in found]
        row["read"] = bool(found)          # a site that would not open is a finding; robots or refusals are not
        return row
    except Exception:   # noqa: BLE001 - one odd site never stops the report
        log.info("Client report could not read one site")
        return row
    row["read"] = True
    emails = any(p.emails for p in pages)
    phones = [p for page in pages for p in page.phones]
    if phones and not row["phone"]:
        row["phone"] = phones[0].replace("tel:", "")
    found = lead_needs.site_needs(pages, "", published_email=emails)
    row["needs"] = [{"key": n.key, "gap": n.gap, "source_url": n.source_url} for n in found]
    return row


def build_market(inputs: ReportInputs, *, candidates: Callable[[Any], list[Candidate]], fetcher_factory: Callable[[str], Any],
                 clock: Callable[[], float] = time.monotonic, deadline: float = DEADLINE_SECONDS,
                 progress: Callable[[str], None] = lambda text: None) -> dict[str, Any]:
    """What was found and read for this place and kind: {"found", "checked", "businesses": [...], "problems"}."""
    started = clock()
    progress(f"Looking for {inputs.kind_label.lower()} near {inputs.place_label}")
    failed = False
    try:
        found = candidates(inputs.run_inputs())
    except Exception:   # noqa: BLE001 - the map failing is a message, not a crash
        log.info("Client report candidate search failed")
        found, failed = [], True
    problems = list(getattr(found, "problems", []) or [])
    if failed:   # 2026-12-08: a map failure is "busy", never "no businesses here"
        problems.append("The map did not answer.")
    uncovered = bool(getattr(found, "uncovered", None))
    found = dedupe(list(found))
    with_site = [c for c in found if has_site(c)][:MAX_WITH_SITE]
    without = [c for c in found if not has_site(c)][:MAX_WITHOUT_SITE]
    rows: list[dict[str, Any]] = []
    for cand in without:
        rows.append({"name": cand.name, "website": "", "phone": cand.phone, "address": cand.address, "read": True,
                     "needs": [{"key": "no_website", "gap": lead_needs.CATALOG["no_website"][0],
                                "source_url": cand.listing_url or MAP_FALLBACK}]})
    if with_site:
        progress(f"Found {len(found)}. Reading {len(with_site)} of their websites")
        pool = ThreadPoolExecutor(max_workers=WORKERS)
        try:
            pending = {pool.submit(_check_one, c, fetcher_factory) for c in with_site}
            while pending:
                left = deadline - (clock() - started)
                if left <= 0:
                    break
                done, pending = wait(pending, timeout=left, return_when=FIRST_COMPLETED)
                for job in done:
                    rows.append(job.result())
                progress(f"Read {sum(1 for r in rows if r['website'])} of {len(with_site)} websites")
            for job in pending:
                job.cancel()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    checked = [r for r in rows if r["read"]]
    return {"found": len(found), "checked": len(checked), "businesses": checked, "problems": problems[:3],
            "uncovered": uncovered}


def report_for(inputs: ReportInputs, market: dict[str, Any], *, show: int = 3, keep: int = 12) -> dict[str, Any]:
    """The report for this visitor: the market with ``fits`` worked out from what they sell, ranked, with tallies."""
    leads = []
    for b in market.get("businesses") or []:
        gaps = []
        for need in b.get("needs") or []:
            if need.get("key") not in lead_needs.CATALOG:
                continue
            _seen, offer, words = lead_needs.CATALOG[need["key"]]
            fits = bool(re.search(words, inputs.service, re.I))
            gaps.append({"key": need["key"], "gap": SEEN[need["key"]], "offer": offer, "fits": fits,
                         "source_url": need.get("source_url") or "", "label": FIXES[need["key"]][0],
                         "fix": FIXES[need["key"]][1]})
        gaps.sort(key=lambda g: (not g["fits"], PRIORITY.index(g["key"])))
        fitting = sum(1 for g in gaps if g["fits"])
        leads.append({**{k: b.get(k, "") for k in ("name", "website", "phone", "address")}, "gaps": gaps, "fitting": fitting})
    leads.sort(key=lambda lead: (-lead["fitting"], -len(lead["gaps"]), lead["name"].lower()))
    with_gaps = [lead for lead in leads if lead["fitting"]]
    tallies = []
    for key in TILE_ORDER:
        count = sum(1 for lead in leads if any(g["key"] == key for g in lead["gaps"]))
        if count:
            tallies.append({"key": key, "count": count, "label": FIXES[key][0], "fix": FIXES[key][1],
                            "fits": any(g["key"] == key and g["fits"] for lead in leads for g in lead["gaps"])})
    tallies.sort(key=lambda t: (not t["fits"], -t["count"]))
    return {"inputs": inputs.as_dict(), "found": market.get("found", 0), "checked": market.get("checked", 0),
            "with_gaps": len(with_gaps), "tallies": tallies[:4], "leads": with_gaps[:keep], "show": show,
            "problems": market.get("problems") or [], "uncovered": bool(market.get("uncovered"))}


def mask(text: str) -> list[dict[str, Any]]:
    """A blacked out name: the first letter shown, every word's length as a bar. The hidden letters are never sent."""
    parts = []
    for n, word in enumerate((text or "").split()[:5]):
        if n == 0:
            parts.append({"shown": word[:1], "hidden": max(len(word) - 1, 1)})
        else:
            parts.append({"shown": "", "hidden": min(len(word), 12)})
    return parts or [{"shown": "", "hidden": 8}]
