"""Lead cards (2026-12-13, Leads first run): what one result card shows. Each card gets one concrete reason the buyer
might fit with its source, where its contact came from, and one primary action. A reason is always an inferred fit: no
current source supplies a buyer's explicit request (see buyer_requests.py), so no card says a buyer asked.

Pure functions over the stored prospect and draft; the template only lays them out."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from gambit.outreach.buyers import BUYER_KINDS
from gambit.outreach.qualify import EXTRA_BUYING_LOCAL, GENERAL_INBOX_REASON, UNCERTAIN_LOCAL, UNSUITABLE_LOCAL
from gambit.outreach.textrules import WANTS_RE

REVIEWABLE = ("proposed", "accepted", "held", "rejected", "failed")


def _quote(text: str, limit: int = 200) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _sentence(text: str) -> str:
    text = " ".join(str(text or "").split()).rstrip(".")
    return (text[:1].upper() + text[1:] + ".") if text else ""


def reason(prospect: dict[str, Any]) -> dict[str, str]:
    """The one strongest reason this buyer might fit, or {} when there is no evidence for it.

    2026-12-13 (owner): {fit, basis, text, url, kind}. ``fit`` says how the evidence connects to the offer; ``basis``
    says what kind of evidence it is, kept apart: "Checked" or "Seen" (a fact Solwise observed), "Solwise's
    reading" (inferred from a quote), "They ask" or "Their words" (the business's own request); ``text`` is the observed words, ``url`` their
    source. Evidence that only describes what the business does has no ``fit`` and kind "fact": a weaker match.
    Order: a cited research signal, a gap on their site that the offer fixes, a page inviting vendors, their own words
    naming the offer, then an AI fit quote from their pages."""
    det = prospect.get("details") or {}
    brief = det.get("brief") or {}
    fact: dict[str, str] = {}
    for s in brief.get("signals") or []:
        if not s.get("quote"):
            continue
        quote = {"text": f"“{_quote(s['quote'])}”", "url": s.get("source_url") or ""}
        why = _sentence(s.get("text") or "")
        if why and _norm_words(why) != _norm_words(s["quote"]):   # the research said how it connects to the offer
            return {**quote, "fit": why, "basis": "Solwise's reading", "kind": "signal"}
        fact = fact or {**quote, "fit": "", "basis": "Seen", "kind": "fact"}
    for n in det.get("needs") or []:
        if n.get("fits") and n.get("gap"):
            return {"text": "", "url": n.get("source_url") or "", "fit": _sentence(n["gap"]), "basis": "Checked",
                    "kind": "need"}
    for e in prospect.get("evidence") or []:   # they invite vendors in general: an explicit request, not this offer
        if e.get("kind") == "vendor_page" and e.get("excerpt"):
            return {"text": f"“{_quote(e['excerpt'])}”", "url": e.get("url") or "", "kind": "vendor_page",
                    "fit": "They invite vendors to offer their services, so a short pitch is welcome.", "basis": "They ask"}
    match = det.get("match") or {}
    if match.get("quote"):
        return {"text": f"“{_quote(match['quote'])}”", "url": match.get("url") or "", "kind": "match",
                "fit": "Their own words name the kind of service you sell.", "basis": "Their words"}
    if fact:
        return fact
    if right_type(prospect):   # 2026-12-21 (owner): their own words say what they are; no need for the offer was seen
        seen = det["buyer_type"]
        return {"text": f"“{_quote(seen['text'])}”", "url": seen.get("url") or "", "kind": "type", "fit": "", "basis": "Seen",
                "label": seen.get("label") or ""}
    for e in prospect.get("evidence") or []:
        if e.get("kind") == "fit" and e.get("excerpt"):
            return {"text": f"“{_quote(e['excerpt'])}”", "url": e.get("url") or "", "kind": "fit", "fit": "",
                    "basis": "Seen"}
    return {}


def right_type(prospect: dict[str, Any]) -> bool:
    """2026-12-21 (owner): the business itself says it is the kind of buyer asked for. An AI fit score, when there is one,
    read more of the site and decides instead."""
    seen = (prospect.get("details") or {}).get("buyer_type") or {}
    return bool(seen.get("ok")) and prospect.get("fit_score") is None


def _norm_words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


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


# addresses that belong to a role or the business as a whole, not to one person
ROLE_LOCAL = frozenset(UNCERTAIN_LOCAL | EXTRA_BUYING_LOCAL | UNSUITABLE_LOCAL
                       | {w for k in BUYER_KINDS.values() for w in k.role_words}
                       | {"contactus", "hi", "service", "services", "estimates", "quotes", "orders", "vendors", "suppliers"})
DEFAULT_FIT_MIN = 6   # the same bar as runs.DEFAULT_FIT_MIN


def address_group(prospect: dict[str, Any]) -> str:
    """"named" for a person's address: the business published a person's name with it, and it is not a role inbox.
    Anything else is "business" (2026-12-13 benchmark: most addresses that are not role words are still the business's
    own, such as its name at a free mail service, so a local part alone never makes a named contact)."""
    local = str(prospect.get("contact_email") or "").split("@")[0].lower()
    return "named" if prospect.get("contact_name") and local not in ROLE_LOCAL else "business"


def email_group(prospect: dict[str, Any], fit_min: int = DEFAULT_FIT_MIN, blocked: bool = False) -> str:
    """2026-12-13 (owner): THE rule for "ready to email", used by the search's stopping counter, the cards, the tally
    and the finished message alike. Returns "named" (a person's address), "business" (an eligible business inbox) or ""
    (not ready: no address, unsubscribed or already emailed, or not eligible).

    An address counts when the business published it itself and it passed the contact checks in qualify.py (designated
    inboxes such as billing@ or careers@ never get this far unless the page says they are for vendors): a qualified or
    approved lead's address, or a general inquiry inbox (info@, contact@...) when the business meets the fit bar."""
    if blocked or not prospect.get("contact_email") or prospect.get("email_status") != "published":
        return ""
    decision = prospect.get("decision")
    proof = strong(prospect, fit_min)
    seen = (prospect.get("details") or {}).get("buyer_type") or {}
    why = reason(prospect)
    if seen.get("ok") is False and why.get("kind") not in ("signal", "vendor_page") and not (why.get("kind") == "match" and not seen.get("seller") and WANTS_RE.search(why["text"])) and prospect.get("fit_score") is None and decision != "approved":
        return ""   # 2026-12-21: the map calls it that kind of buyer, its own site does not
    general = str(prospect.get("reason") or "").startswith(GENERAL_INBOX_REASON)
    if decision in ("qualified", "approved") or (decision == "held" and general and (proof or right_type(prospect))):
        return address_group(prospect)
    return ""


def action(prospect: dict[str, Any], draft: dict[str, Any] | None, blocked: bool = False,
           fit_min: int = DEFAULT_FIT_MIN) -> dict[str, str]:
    """{kind, label, href}: the card's one primary action. ``blocked``: the address unsubscribed or was already emailed,
    so no email is offered for it. "Write email" only for an address ``email_group`` counts as ready."""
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
    if draft is None and email_group(prospect, fit_min, blocked):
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
    """Evidence tied to the offer: a reason from their own pages or research, or an AI fit score at or above the bar.
    2026-12-21 (owner): a business of the right type with no such evidence is a lead of its own kind, not a strong one.
    2026-12-13 (owner): evidence that only describes what the business does is a weaker match, whatever the score."""
    kind = reason(prospect).get("kind")
    if kind == "fact":
        return False
    if (prospect.get("fit_score") or 0) >= fit_min:
        return True
    if ((prospect.get("details") or {}).get("buyer_type") or {}).get("seller"):
        return False   # 2026-12-21 (owner): a store that sells to roofers is not a roofer, whatever its site says about the offer
    return kind in ("signal", "need", "vendor_page", "match")


READY_TO_EMAIL = ("review", "write")   # an email the user can review or have written now
EMAILED = ("sent", "uncertain")


def tally(good: list[dict], weaker: list[dict], *, found: bool = False) -> dict[str, int]:
    """2026-12-13 (review): the one set of counts the summary line and the finished run's message both use. An address
    found is not the same as one the user can email: unsubscribed, already emailed or sent ones are not ready."""
    cards = good + weaker
    # 2026-12-22: ``found`` counts what the search found, so a lead you have emailed since still counts as one it found
    ready = [c for c in cards if c["action"]["kind"] in READY_TO_EMAIL + (EMAILED if found else ())]
    typed = sum(1 for c in good if c.get("typed"))
    return {"good": len(good) - typed, "typed": typed, "weaker": len(weaker), "total": len(cards),
            "email_found": sum(1 for c in cards if c["prospect"].get("contact_email")),
            "ready_to_email": len(ready),
            "named": sum(1 for c in ready if address_group(c["prospect"]) == "named"),
            "business": sum(1 for c in ready if address_group(c["prospect"]) == "business"),
            "to_call": sum(1 for c in cards if c["action"]["kind"] == "call"),
            "emailed": sum(1 for c in cards if c["action"]["kind"] in EMAILED)}


def typed_note(n: int) -> str:
    """2026-12-21 (owner): right-type leads are said apart from the ones with proof."""
    return f"{n} {'is' if n == 1 else 'are'} the kind of buyer you asked for, with no specific need seen."


def ready_breakdown(named: int, business: int) -> str:
    """The two kinds of email-ready lead, said apart (2026-12-13, owner)."""
    return (f"Ready to email: {named} named contact{'' if named == 1 else 's'} and {business} business "
            f"inbox{'' if business == 1 else 'es'}.")


def finish_message(t: dict[str, int], asked: int, anywhere: bool, *, ready_target: bool = False, nationwide: bool = False,
                   run_message: str = "") -> str:
    """What a finished run found, in the same numbers as the summary line.

    2026-12-13 (owner): with ``ready_target`` (the free path) the count asked for is businesses ready to email; those to
    call are reported apart, and the run's own reason for stopping short (source exhausted, or a time or work limit) is
    kept."""
    if ready_target:
        ready, calls = t["ready_to_email"], t["to_call"]
        found = f"{ready} of the {asked} businesses ready to email you asked for, plus {calls} to call."
        if ready and "named" in t:   # 2026-12-13 (owner): named contacts and business inboxes said apart
            found += " " + ready_breakdown(t["named"], t["business"])
        if t.get("typed"):   # 2026-12-21 (owner): never let a right-type lead read as one with proof
            found += " " + typed_note(t["typed"])
        if ready > asked:   # 2026-12-22: "Found 7 of the 3" read as a mistake
            found = found.replace(f"{ready} of the {asked} businesses ready to email you asked for",
                                  f"{ready} businesses ready to email (you asked for {asked})", 1)
        if ready >= asked:
            return f"Found {found}"
        why = re.search(r"the search stopped because [^.]+\.", run_message or "")
        more = ("Nationwide covers only the states listed beside it." if nationwide else
                "Describe your buyers more broadly to find more." if anywhere else "Add nearby cities or ZIP codes to find more.")
        return " ".join(x for x in (f"Found {found}", why.group(0)[0].upper() + why.group(0)[1:] if why else "", more) if x)
    matches = f"{t['good']} good match{'' if t['good'] == 1 else 'es'}"
    found = (f"Found {t['total']} of the {asked} businesses you asked for: {matches} and {t['weaker']} weaker."
             if t["weaker"] else f"Found {t['total']} of the {asked} businesses you asked for: {matches}.")
    if t.get("typed"):
        found += " " + typed_note(t["typed"])
    if t["total"] >= asked:
        return found
    more = "Describe your buyers more broadly to find more." if anywhere else "Add nearby cities or ZIP codes to find more."
    return f"{found} {more}"


def held_to_read(prospect: dict[str, Any]) -> bool:
    """Held with a reason and an address: its owner reads the reason, then approves it or leaves it."""
    return bool(prospect.get("decision") == "held" and prospect.get("reason") and prospect.get("contact_email")
                and prospect.get("email_status") == "published")


def is_lead(prospect: dict[str, Any], draft: dict[str, Any] | None) -> bool:
    """A lead is counted, drafted, or has an email to write to; a held business with nothing to act on is not. The one
    rule for the results page and Your leads (2026-12-22)."""
    return prospect.get("decision") != "skipped" and bool(
        draft is not None or (prospect.get("details") or {}).get("lead")
        or (prospect.get("decision") in ("qualified", "approved") and prospect.get("contact_email")))


def card(prospect: dict[str, Any], draft: dict[str, Any] | None, fit_min: int = DEFAULT_FIT_MIN, *,
         blocked: bool = False) -> dict[str, Any]:
    """What one lead shows, on a results page or its own page (2026-12-22)."""
    why, proof = reason(prospect), strong(prospect, fit_min)
    return {"prospect": prospect, "draft": draft, "reason": why, "email_source": email_source(prospect),
            "action": action(prospect, draft, blocked, fit_min), "strong": proof,
            "typed": right_type(prospect) and not proof and why.get("kind") == "type"}


def build(prospects: list[dict[str, Any]], drafts: list[dict[str, Any]], fit_min: int,
          blocked: set[int] | frozenset[int] = frozenset()) -> tuple[list[dict], list[dict]]:
    """(cards that count, weaker cards), each best first; right-type leads with no proof come after the strong ones and
    carry ``typed``. Order: evidence, then an email to write to, then a phone, then fit score.
    A card is a lead (counted, drafted, or with an email to write to); a held business with nothing to act on is not."""
    by_prospect = {d["prospect_id"]: d for d in drafts}
    cards = [card(p, by_prospect.get(p["id"]), fit_min, blocked=p["id"] in blocked)
             for p in prospects if is_lead(p, by_prospect.get(p["id"]))]
    cards.sort(key=lambda c: (not c["strong"], not c["typed"], not c["prospect"].get("contact_email"),
                              not (c["prospect"].get("details") or {}).get("phones"),
                              -(c["prospect"].get("fit_score") or 0), c["prospect"]["id"]))
    counted = [c for c in cards if c["strong"] or c["typed"]]
    return counted, [c for c in cards if not (c["strong"] or c["typed"])]
