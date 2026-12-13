"""Lead cards (2026-12-13, Leads first run): what one result card shows. Each card gets one concrete reason the buyer
might fit with its source, where its contact came from, and one primary action. A reason is always an inferred fit: no
current source supplies a buyer's explicit request (see buyer_requests.py), so no card says a buyer asked.

Pure functions over the stored prospect and draft; the template only lays them out."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

REVIEWABLE = ("proposed", "accepted", "held", "rejected", "failed")


def _quote(text: str, limit: int = 200) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def reason(prospect: dict[str, Any]) -> dict[str, str]:
    """{text, url, kind}: the one strongest reason this buyer might fit, or {} when there is no evidence for it.
    Order: a cited research signal, a gap on their site that the offer fixes, a page inviting vendors, their own words
    naming the offer, then an AI fit quote from their pages."""
    det = prospect.get("details") or {}
    brief = det.get("brief") or {}
    for s in brief.get("signals") or []:
        if s.get("quote"):
            return {"text": f"“{_quote(s['quote'])}”", "url": s.get("source_url") or "", "kind": "signal"}
    for n in det.get("needs") or []:
        if n.get("fits") and n.get("gap"):
            return {"text": n["gap"], "url": n.get("source_url") or "", "kind": "need"}
    for e in prospect.get("evidence") or []:   # they invite vendors in general: still an inferred fit for this offer
        if e.get("kind") == "vendor_page" and e.get("excerpt"):
            return {"text": f"Their site invites vendors: “{_quote(e['excerpt'])}”", "url": e.get("url") or "",
                    "kind": "vendor_page"}
    match = det.get("match") or {}
    if match.get("quote"):
        return {"text": f"Their site says “{_quote(match['quote'])}”", "url": match.get("url") or "", "kind": "match"}
    for e in prospect.get("evidence") or []:
        if e.get("kind") == "fit" and e.get("excerpt"):
            return {"text": f"“{_quote(e['excerpt'])}”", "url": e.get("url") or "", "kind": "fit"}
    return {}


def email_source(prospect: dict[str, Any]) -> str:
    """Where the address came from, in plain words. "" when there is no address."""
    if not prospect.get("contact_email"):
        return ""
    came = (prospect.get("details") or {}).get("email_from") or {}
    how = came.get("how") or ("their website" if prospect.get("email_status") == "published" else "")
    if how == "typed":
        return "You added it"
    if how == "their website":
        host = _host(came.get("source_url") or "")
        own = _host(prospect.get("website") or "") or str(prospect.get("domain") or "").lower()
        if host and own and host != own and not host.endswith("." + own):   # the page is not theirs: say whose it is
            return f"Published on {host}, not their own site. Delivery not checked"
        return ("Published by the business on its own site (a different mail domain). Delivery not checked"
                if came.get("other_domain") else "Published by the business on its own site. Delivery not checked")
    return f"From {how}, not their own site. Check it before you write" if how else "Check this address before you write"


def _host(url: str) -> str:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def tel(value: str) -> str:
    return re.sub(r"[^\d+]", "", value or "")


def action(prospect: dict[str, Any], draft: dict[str, Any] | None, blocked: bool = False) -> dict[str, str]:
    """{kind, label, href}: the card's one primary action. ``blocked``: the address unsubscribed or was already emailed,
    so no email is offered for it."""
    det = prospect.get("details") or {}
    if draft is not None:
        if draft.get("status") == "sent":
            return {"kind": "sent", "label": "Email sent", "href": ""}
        if draft.get("status") == "uncertain":
            return {"kind": "uncertain", "label": "Check if it was sent", "href": ""}
        if prospect.get("contact_email") and draft.get("status") in REVIEWABLE:
            return {"kind": "review", "label": "Review email", "href": ""}
    if blocked and draft is None:
        return {"kind": "blocked", "label": "Unsubscribed or already emailed", "href": ""}
    if prospect.get("contact_email") and prospect.get("email_status") == "published" \
            and prospect.get("decision") in ("qualified", "held", "approved") and draft is None:
        return {"kind": "write", "label": "Write email", "href": ""}
    phones = det.get("phones") or []
    if phones:
        return {"kind": "call", "label": f"Call {phones[0].get('value', '')}", "href": f"tel:{tel(phones[0].get('value', ''))}"}
    form = (det.get("contact_form") or {}).get("url") or ""
    if form.startswith(("http://", "https://")):
        return {"kind": "form", "label": "Open contact form", "href": form}
    site = str(prospect.get("website") or "")
    if site.startswith(("http://", "https://")):   # no inquiry form (a newsletter signup is not one): their site itself
        return {"kind": "site", "label": "Visit website", "href": site}
    return {"kind": "add", "label": "Add their email", "href": ""}


def strong(prospect: dict[str, Any], fit_min: int) -> bool:
    """Evidence tied to the offer: a reason from their own pages or research, or an AI fit score at or above the bar."""
    if (prospect.get("fit_score") or 0) >= fit_min:
        return True
    return reason(prospect).get("kind") in ("signal", "need", "vendor_page", "match")


READY_TO_EMAIL = ("review", "write")   # an email the user can review or have written now


def tally(good: list[dict], weaker: list[dict]) -> dict[str, int]:
    """2026-12-13 (review): the one set of counts the summary line and the finished run's message both use. An address
    found is not the same as one the user can email: unsubscribed, already emailed or sent ones are not ready."""
    cards = good + weaker
    return {"good": len(good), "weaker": len(weaker), "total": len(cards),
            "email_found": sum(1 for c in cards if c["prospect"].get("contact_email")),
            "ready_to_email": sum(1 for c in cards if c["action"]["kind"] in READY_TO_EMAIL),
            "to_call": sum(1 for c in cards if c["action"]["kind"] == "call")}


def finish_message(t: dict[str, int], asked: int, anywhere: bool, *, ready_target: bool = False, nationwide: bool = False,
                   run_message: str = "") -> str:
    """What a finished run found, in the same numbers as the summary line.

    2026-12-13 (owner): with ``ready_target`` (the free path) the count asked for is businesses ready to email; those to
    call are reported apart, and the run's own reason for stopping short (source exhausted, or a time or work limit) is
    kept."""
    if ready_target:
        ready, calls = t["ready_to_email"], t["to_call"]
        found = f"{ready} of the {asked} businesses ready to email you asked for, plus {calls} to call."
        if ready >= asked:
            return f"Found {found}"
        why = re.search(r"the search stopped because [^.]+\.", run_message or "")
        more = ("Nationwide covers only the states listed beside it." if nationwide else
                "Describe your buyers more broadly to find more." if anywhere else "Add nearby cities or ZIP codes to find more.")
        return " ".join(x for x in (f"Found {found}", why.group(0)[0].upper() + why.group(0)[1:] if why else "", more) if x)
    matches = f"{t['good']} good match{'' if t['good'] == 1 else 'es'}"
    found = (f"Found {t['total']} of the {asked} businesses you asked for: {matches} and {t['weaker']} weaker."
             if t["weaker"] else f"Found {t['total']} of the {asked} businesses you asked for: {matches}.")
    if t["total"] >= asked:
        return found
    more = "Describe your buyers more broadly to find more." if anywhere else "Add nearby cities or ZIP codes to find more."
    return f"{found} {more}"


def build(prospects: list[dict[str, Any]], drafts: list[dict[str, Any]], fit_min: int,
          blocked: set[int] | frozenset[int] = frozenset()) -> tuple[list[dict], list[dict]]:
    """(strong cards, weaker cards), each best first: evidence, then an email to write to, then a phone, then fit score.
    A card is a lead (counted, drafted, or with an email to write to); a held business with nothing to act on is not."""
    by_prospect = {d["prospect_id"]: d for d in drafts}
    picked = [p for p in prospects if p.get("decision") != "skipped" and (
        p["id"] in by_prospect or (p.get("details") or {}).get("lead")
        or (p.get("decision") in ("qualified", "approved") and p.get("contact_email")))]
    cards = []
    for p in picked:
        d = by_prospect.get(p["id"])
        cards.append({"prospect": p, "draft": d, "reason": reason(p), "email_source": email_source(p),
                      "action": action(p, d, p["id"] in blocked), "strong": strong(p, fit_min)})
    cards.sort(key=lambda c: (not c["strong"], not c["prospect"].get("contact_email"),
                              not (c["prospect"].get("details") or {}).get("phones"),
                              -(c["prospect"].get("fit_score") or 0), c["prospect"]["id"]))
    return [c for c in cards if c["strong"]], [c for c in cards if not c["strong"]]
