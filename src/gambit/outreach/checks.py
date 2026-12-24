"""Copy checks and send checks (2026-11-21). Deterministic; ported from the Outreach Agent engine's ``pipeline.py``
(commit 97e0b77). Copy checks run on every draft and every edit; send checks run again immediately before each send."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from typing import Any

from gambit.outreach.htmlparse import SINGLE_EMAIL_RE, sentences
from gambit.outreach.render import Rendered
from gambit.outreach.textrules import (ALARM_RE, BANNED_PHRASES, FALSE_CONTACT_RE, NEED_IMPLYING, NOT_AN_AD_RE, RUDE_RE, SAVES_RE,
                                      UNBACKED_RE, content_tokens, find_dashes, intent_claims, need_claims, word_count)

NUMBER_WORDS = {"two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "dozen", "hundred", "thousand"}
SENDABLE_DECISIONS = ("qualified", "approved")
INTENT_PROBLEM = ("Nothing shows they asked to hear from you, so do not say they did ({phrase!r}). Quote their page "
                  "instead.")
NEED_PROBLEM = ("Nothing shows they need this, so describe what you saw and ask instead of concluding it ({phrase!r}).")


def send_key(owner_id: str, recipient: str) -> str:
    """One first email per owner per recipient, across all runs."""
    return hashlib.sha256(f"first_contact|{owner_id}|{recipient.lower()}".encode()).hexdigest()[:32]


def protected_spans(sender: dict[str, Any], prospect: dict[str, Any]) -> list[str]:
    brief = ((prospect.get("details") or {}).get("brief") or {}) if isinstance(prospect.get("details"), dict) else {}
    spans = [sender.get("business_name", ""), sender.get("sender_name", ""), sender.get("postal_address", ""),
             prospect.get("contact_name") or "", prospect.get("organization") or "",
             str((brief.get("owner") or {}).get("text") or "")]   # review M13: the brief's owner name is a name
    # 2026-12-17 (proposal preview): words joined by a dash inside a posted request's own text ("federation-wide") are
    # quoted as posted, so the dash rule neither flags nor rewrites them. Only "request" evidence carries this; business
    # leads have none, so their drafts are unchanged.
    for e in prospect.get("evidence") or []:
        if isinstance(e, dict) and e.get("kind") == "request":
            spans += _REQUEST_DASHED.findall(str(e.get("excerpt") or ""))
    return [s for s in spans if s]


def verbatim_facts(sender: dict[str, Any]) -> list[str]:
    """Approved sender facts taken from the user's pasted résumé (2026-12-18). The automatic dash rewrite leaves them
    exactly as pasted; the copy checks still read them, so a dash in one still holds the draft for the user's edit."""
    return [str(f.get("text") or "") for f in (sender.get("facts") or [])
            if isinstance(f, dict) and f.get("approved") and f.get("source") == "resume" and f.get("text")]


_REQUEST_DASHED = re.compile(r"\w+(?:[" + re.escape("-\u2010\u2011\u2013\u2014") + r"]\w+)+")


def copy_problems(packet: dict, draft: dict, sender: dict[str, Any], prospect: dict[str, Any]) -> list[str]:
    """Problems a rewrite could fix. Empty list means the copy passes."""
    p: list[str] = []
    subject, body = str(draft.get("subject", "")), str(draft.get("body", ""))
    prose = body
    for s in protected_spans(sender, prospect):
        prose = prose.replace(s, "")
    if find_dashes(subject) or find_dashes(prose):
        p.append("Remove the dash characters.")
    if packet.get("pro"):   # 2026-11-26: the call opener and the text are held to the same house rules
        opener, text = str(draft.get("call_opener") or ""), str(draft.get("text_message") or "")
        if not opener.strip() or not text.strip():
            p.append("Write the call opener and the text too.")
        if len(text) > 300:
            p.append(f"Keep the text under 300 characters (it has {len(text)}).")
        spoken = opener + " " + text
        for span in protected_spans(sender, prospect):
            spoken = spoken.replace(span, "")
        if find_dashes(spoken):
            p.append("Remove the dash characters from the call opener and the text.")
        if "!" in opener + text or re.search(r"https?://|\b[RS]\d+\b", opener + " " + text):
            p.append("No exclamation marks, links or research ids in the call opener and the text.")
        for label, key, low_w, high_w in (("first follow up", "follow_up_1", 30, 70), ("second follow up", "follow_up_2", 25, 50)):
            if key not in draft:   # a draft written before follow ups existed keeps passing
                continue
            fu = str(draft.get(key) or "")
            fu_prose = fu
            for span in protected_spans(sender, prospect):
                fu_prose = fu_prose.replace(span, "")
            fwc = word_count(fu)
            if not low_w <= fwc <= high_w:
                p.append(f"Keep the {label} between {low_w} and {high_w} words (it has {fwc}).")
            if find_dashes(fu_prose) or "!" in fu or re.search(r"https?://|\b[RS]\d+\b", fu):
                p.append(f"No dashes, exclamation marks, links or research ids in the {label}.")
            if fu.count("?") != 1 or not fu.strip().endswith("?"):
                p.append(f"End the {label} with exactly one question.")
    spoken_extra = (" " + " ".join(str(draft.get(k) or "") for k in ("call_opener", "text_message", "follow_up_1", "follow_up_2"))
                    if packet.get("pro") else "")
    low = (subject + " " + body + spoken_extra).lower()
    for phrase in BANNED_PHRASES:
        if phrase in low:
            p.append(f"Remove the phrase {phrase!r}.")
    if packet.get("demand_level") == "fit":   # 2026-12-12: every packet, Classic and Pro (see drafting.build_packet)
        for phrase in NEED_IMPLYING:
            if phrase in low:
                p.append(f"They have not asked for this, so do not imply a problem ({phrase!r}).")
    for phrase in intent_claims(subject + " " + body + spoken_extra):
        p.append(INTENT_PROBLEM.format(phrase=phrase))
    for phrase in need_claims(subject + " " + body + spoken_extra):
        p.append(NEED_PROBLEM.format(phrase=phrase))
    said = (subject + "\n" + body + spoken_extra).replace("’", "'")
    quoted = json.dumps(packet).replace("’", "'").lower()   # their own words, and the sender's approved facts, may be repeated
    for rule, problem in ((FALSE_CONTACT_RE, "You have not been in touch before, so do not say or suggest you have ({phrase!r})."),
                          (ALARM_RE, "Do not alarm them with a bill, a rule or a threat ({phrase!r})."),
                          (NOT_AN_AD_RE, "This email is an advertisement, so do not say otherwise ({phrase!r})."),
                          (RUDE_RE, "Do not criticize them ({phrase!r}). Say what you saw and ask."),
                          (SAVES_RE, "Do not promise savings ({phrase!r})."),
                          (UNBACKED_RE, "None of your approved facts says {phrase!r}. Add it to your facts first, or take it out.")):
        for phrase in dict.fromkeys(m.group(0).lower() for m in rule.finditer(said)):
            if phrase not in quoted:
                p.append(problem.format(phrase=phrase))
    lead_fact = packet.get("lead_fact")   # 2026-12-13: the card's evidence is the reason the email gives
    if lead_fact and lead_fact not in [str(u) for u in draft.get("facts_used", [])]:
        p.append(f"Open with the detail the lead was chosen for ({lead_fact}).")
    low_words, high_words = (packet.get("length") or [40, 100])[:2]
    wc = word_count(body)
    if not low_words <= wc <= high_words:
        p.append(f"Keep the email between {low_words} and {high_words} words (it has {wc}).")
    if body.count("?") != 1 or not body.strip().endswith("?"):
        p.append("End with exactly one question: one ask.")
    if not subject.strip() or len(subject) > 60 or "\r" in subject or "\n" in subject:
        p.append("The subject must be one line of 1 to 60 characters.")
    if re.match(r"^\s*(?:re|fw|fwd)\s*:", subject, re.I):
        p.append("Use an original subject for a first contact, without a reply or forward prefix.")
    if "!" in subject + body:
        p.append("Remove the exclamation marks.")
    allowed_caps = set(re.findall(r"\b[A-Z]{5,}\b", json.dumps(packet)))
    if set(re.findall(r"\b[A-Z]{5,}\b", subject + " " + body)) - allowed_caps:
        p.append("Avoid all capital words.")
    if re.search(r"\b[RS]\d+\b|evidence|excerpt|https?://|fixture://|\bwww\.", body):
        p.append("Research notes or ids leaked into the email.")
    ids = {f["evidence_id"] for f in packet["recipient_facts"]} | {f["id"] for f in packet["sender"]["facts"]}
    used = [str(u) for u in draft.get("facts_used", [])]
    unknown = [u for u in used if u not in ids]
    if unknown:
        p.append(f"Unknown fact ids {unknown}.")
    if not any(u.startswith("R") for u in used if u in ids) or not any(u.startswith("S") for u in used if u in ids):
        p.append("Use one verified detail about them and one approved fact about you.")
    support = json.dumps({k: v for k, v in packet.items() if k != "angle"}).lower()   # the AI's angle is not a checked fact
    packet_numbers = {n.strip(".,") for n in re.findall(r"\d[\d,.]*", support)}
    for n in re.findall(r"\d[\d,.]*", subject + " " + body + spoken_extra):   # also inside tokens such as 5k or 3x
        if n.strip(".,") not in packet_numbers:
            p.append(f"The number {n.strip('.,')} is not backed by a fact.")
    packet_words = set(re.findall(r"[a-z]+", support))
    for w in re.findall(r"[a-z]+", (body + spoken_extra).lower()):
        if w in NUMBER_WORDS and w not in packet_words:
            p.append(f"The quantity {w!r} is not backed by a fact.")
    sents = sentences(body.split("\n\n")[0])
    opening = sents[0] if sents else body
    recipient = set()
    for f in packet["recipient_facts"]:
        recipient |= content_tokens(" ".join(str(v) for k, v in f.items() if k not in ("evidence_id", "kind")))
    recipient |= content_tokens(str(packet["recipient"].get("organization") or ""))
    sender_tokens = content_tokens(json.dumps(packet["sender"]))
    if len((content_tokens(opening) & recipient) - (sender_tokens - recipient)) < 2:
        p.append("Open with something specific to them; this opening could go to anyone.")
    return p


def send_problems(store: Any, owner_id: str, prospect: dict[str, Any], sender: dict[str, Any] | None,
                  rendered: Rendered) -> list[str]:
    """Problems that hold or block a send, rechecked right before sending."""
    p: list[str] = []
    sender = sender or {}
    # 2026-12-12 (buyer intent): a draft written or accepted before the intent rules ("in response to your invitation")
    # is held here, with the same words the copy checks use, so Edit fixes it the usual way
    for phrase in intent_claims(rendered.subject + "\n" + rendered.text):
        p.append(INTENT_PROBLEM.format(phrase=phrase))
    for field in rendered.identity_dash_fields:
        p.append(f"Your {field} contains a dash. Add a version without dashes in your sender details.")
    if not rendered.identity_dash_fields and find_dashes(rendered.subject + "\n" + rendered.text):
        p.append("The final email contains a dash character.")
    for key, label in (("business_name", "business name"), ("sender_name", "name"), ("postal_address", "postal address")):
        if not str(sender.get(key) or "").strip():
            p.append(f"Add your {label} in your sender details (required in every email).")
    address = str(sender.get("postal_address") or "").strip()
    if address and (not re.search(r"\d", address) or len(re.findall(r"\w+", address)) < 3):   # "asdf" is no address (2026-12-23)
        p.append("Your postal address looks incomplete. Add the street or PO box, the city, the state and the ZIP code.")
    if str(sender.get("reply_to") or "").strip() and not SINGLE_EMAIL_RE.fullmatch(str(sender["reply_to"]).strip()):
        p.append("Your reply address is not an email address. Fix it in your sender details.")
    email = (prospect.get("contact_email") or "").lower()
    decision = prospect.get("decision") or prospect.get("prospect_decision")
    if decision not in SENDABLE_DECISIONS:
        p.append("This prospect is held and not approved.")
    domain = str(prospect.get("domain") or "").lower()
    # 2026-11-26 (Outreach Pro, owner): an address from a cited listing, or one the user typed, need not be on the domain
    came = (prospect.get("details") or {}).get("email_from") or {}
    how = str(came.get("how") or "their website")
    # 2026-12-13 (Leads first run, review): a mailbox on another domain that the business linked on its own page (for
    # example its Gmail) is allowed when that page is on the business's own domain
    page_host = (urllib.parse.urlsplit(str(came.get("source_url") or "")).hostname or "").lower()
    domain_of_site = str(prospect.get("domain") or "").lower()
    own_page = bool(page_host and domain_of_site) and (page_host == domain_of_site or page_host.endswith("." + domain_of_site))
    own_rule = how == "their website" and not (came.get("other_domain") is True and own_page)
    if prospect.get("email_status") != "published" or not email or not SINGLE_EMAIL_RE.fullmatch(email) \
            or (own_rule and domain and not (email.rsplit("@", 1)[-1] == domain or email.rsplit("@", 1)[-1].endswith("." + domain))):
        p.append("The address was not published by the organization on its own site.")
    if email and store.is_suppressed(owner_id, email):
        p.append("This address has unsubscribed.")
    if email and store.contacted(owner_id, email):
        p.append("You have already emailed this address." if store.contacted(owner_id, email, by_me=True) else
                 "Someone at your agency has already emailed this address.")
    return p
