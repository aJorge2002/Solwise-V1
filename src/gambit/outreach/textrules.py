"""Deterministic copy rules: the zero dash rule, banned phrases, and helpers.

Ported unchanged from the Outreach Agent engine (commit 97e0b77), except the generic stop words."""
from __future__ import annotations

import re

# Every character we treat as a visible dash in email copy.
DASH_CHARS = {
    "-": "hyphen-minus",
    "­": "soft hyphen",
    "‐": "hyphen",
    "‑": "non-breaking hyphen",
    "‒": "figure dash",
    "–": "en dash",
    "—": "em dash",
    "―": "horizontal bar",
    "⁃": "hyphen bullet",
    "−": "minus sign",
    "⸺": "two-em dash",
    "⸻": "three-em dash",
    "﹘": "small em dash",
    "﹣": "small hyphen-minus",
    "－": "fullwidth hyphen-minus",
}
DASH_RE = re.compile("[" + "".join(re.escape(c) for c in DASH_CHARS) + "]")

URL_RE = re.compile(r"https?://\S+|fixture://\S+")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def find_dashes(text: str) -> list[tuple[int, str]]:
    return [(m.start(), DASH_CHARS[m.group()]) for m in DASH_RE.finditer(text)]


def has_dash(text: str) -> bool:
    return bool(DASH_RE.search(text or ""))


def rewrite_prose_dashes(text: str, protected: list[str]) -> str:
    """Rewrite dashes in ordinary prose without touching protected spans
    (names, addresses, URLs, email addresses). Protected spans that contain a
    dash are left alone; validation will then hold the draft."""
    spans = list(protected) + URL_RE.findall(text) + EMAIL_RE.findall(text)
    placeholders = {}
    for i, span in enumerate(sorted(set(s for s in spans if s), key=len, reverse=True)):
        token = f"\u0000{i}\u0000"
        placeholders[token] = span
        text = text.replace(span, token)
    text = text.replace("­", "")
    # Number ranges first (before the comma rules): "55–100" -> "55 to 100".
    text = re.sub(r"(\d)\s*[‒–]\s*(\d)", r"\1 to \2", text)
    # Spaced dashes used as punctuation become commas.
    text = re.sub(r"\s+[‒–—―−\-]{1,2}\s+", ", ", text)
    # Unspaced em/en dashes between words also become commas.
    text = re.sub(r"(?<=\w)[–—―](?=\w)", ", ", text)
    # Hyphenated compounds: "follow-up" -> "follow up", "e-mail" -> "email".
    text = re.sub(r"\be-mail\b", "email", text, flags=re.I)
    text = re.sub(r"(?<=[A-Za-z0-9])[\-‐‑](?=[A-Za-z0-9])", " ", text)
    text = DASH_RE.sub(" ", text)  # anything left (protected spans are placeholders)
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r" ,", ",", text)
    for token, span in placeholders.items():
        text = text.replace(token, span)
    return text


BANNED_PHRASES = [
    "just reaching out", "just wanted to", "hope this finds you", "hope you're well",
    "hope you are well", "i came across", "touching base", "circle back", "quick question",
    "amazing", "incredible", "world class", "world-class", "best in class", "game changer",
    "revolutionary", "act now", "limited time", "don't miss", "before it's too late",
    "urgent", "guarantee", "guaranteed", "save you", "cut your costs", "lower your bills",
    "%", "dear sir", "dear madam", "to whom it may concern", "as per", "synergy",
    "i noticed your website", "love what you", "big fan",
]

# Phrases that imply the buyer has a problem or is shopping. Not allowed for
# fit only prospects.
NEED_IMPLYING = [
    "your system", "your units are", "failing", "breakdown", "break down", "repairs you need",
    "problem with", "issues with", "replace your", "looking for a new vendor",
    "shopping for", "your current vendor", "unhappy", "costing you", "inefficient",
    "out of date", "outdated", "aging equipment", "old equipment",
]

# 2026-12-12 (buyer intent): phrases that say the buyer asked for help, invited a pitch, or is hiring. No workflow can
# establish such a request yet (nothing reads a verified request attributable to the buyer), so these are held in every
# draft, at the copy checks and again right before sending. A quote of their own page is still allowed.
# Review of PR #132 (F1): the claim may also come with a word or two before the verb ("you're currently hiring"), in
# another tense ("you were looking", "you've asked"), about their team ("your office is looking for"), or as a pretend
# reply ("thanks for reaching out", "your inquiry"), which makes a first email look like an answer.
_CLAIM_SUBJECT = r"(?:you|your (?:team|office|company|business|firm|shop|organization|practice))"
_CLAIM_AUX = r"(?:'re|'s|'ve been|\s+(?:are|is|were|was|have been|has been|had been))"
INTENT_CLAIM_RE = re.compile(
    r"\b(?:in response to your|responding to your|your invitation|you invited|"
    r"your (?:request|rfp|rfq|posting|job post(?:ing)?|inquiry|enquiry)|"
    r"you(?:'ve|\s+have|\s+had)?\s+(?:requested|asked|posted|reached out|contacted|inquired|enquired|got in touch)|"
    r"(?:thanks|thank you) for (?:reaching out|getting in touch|contacting|your (?:interest|inquiry|enquiry|message|"
    r"note|email))|as requested|per your request|"
    + _CLAIM_SUBJECT + _CLAIM_AUX + r"(?:\s+\w+){0,2}?\s+(?:looking|seeking|searching|hiring|accepting|in the market)|"
    r"your search for|you need (?:help|someone|a provider|a vendor|a contractor))\b", re.I)


# 2026-12-13 (owner review of Part 2): phrases that say the buyer needs, lacks or would gain from the offer. Public
# evidence shows what a business does or what its site has, never that it needs the sender's service, so a draft may
# describe the evidence and ask, but not draw this conclusion for them.
NEED_CLAIM_RE = re.compile(
    r"\b(?:you(?:'d|'ll|\s+would|\s+will|\s+could|\s+might)?\s+(?:really\s+)?(?:need|benefit|gain)|"
    r"(?:your|their) (?:need|needs) (?:for|a|an|better|more)|you(?:'re|\s+are) (?:missing|lacking)|you lack|"
    r"(?:your|the) team (?:needs|would benefit)|struggl\w*|pain points?|could (?:really )?use (?:a|an|some|better)|"
    r"would (?:really )?benefit)\b", re.I)


# 2026-12-23 (independent test): what an edited email must not say to a stranger. A meeting, a call or an earlier email that never
# was; a bill, a violation or a threat; and that the email is no advertisement.
FALSE_CONTACT_RE = re.compile(
    r"\b(?:as (?:we )?(?:discussed|agreed|promised|talked about)|we (?:spoke|talked|met) (?:last|on|at|about|with|earlier|before|yesterday)|we (?:spoke|talked|met)(?=[.,])|"
    r"(?:it was |was )(?:\w+ )?(?:great|good|nice|lovely|a pleasure) (?:to (?:meet|talk|speak)|meeting|talking|speaking|chatting)(?: (?:to|with))? you|"
    r"(?:your|the) (?:\w+ )?(?:manager|colleague|assistant|boss|receptionist|owner|partner|coworker) (?:told|asked|said|gave|suggested|recommended)|(?:thanks|thank you) for (?:the|your|our) (?:\w+ )?(?:call|meeting|chat|time|visit)|you (?:signed up|subscribed|opted in|agreed to)|"
    r"(?:my|our) (?:last|previous|earlier|recent) (?:e ?mails?|calls?|messages?|conversations?|meetings?|letters?)|following up on (?:my|our|the)|per our (?:call|conversation|discussion|meeting)|"
    r"(?:referred|recommended) (?:me|us) to you|i(?:'m| am) (?:one of )?your (?:\w+ )?(?:customers?|tenants?|clients?|patients?|neighbou?rs?|members?)|i am one of your)\b", re.I)
ALARM_RE = re.compile(
    r"\b(?:overdue|past due|(?:second|third|last|final) notice|(?:legal|court) action|lawsuits?|in violation|violat(?:e|es|ed|ing) (?:the |a )?(?:\w+ ){0,2}(?:codes?|laws?|ordinances?|rules?|regulations?)|code violations?|"
    r"the (?:city|county|state|law|government) requires|you (?:are|will be) (?:required|fined)|your (?:account|license|listing) (?:will be|has been|is) (?:closed|suspended|cancell?ed|terminated)|"
    r"invoices? (?:attached|due|enclosed|for)|payment (?:due|required))\b", re.I)
NOT_AN_AD_RE = re.compile(r"\b(?:not|isn't|never) (?:an? )?(?:advertisement|advertising|ad|sales (?:e ?mail|pitch)|solicitation|marketing)\b|\bno need to unsubscribe\b|\bdo not unsubscribe\b", re.I)
RUDE_RE = re.compile(r"\b(?:your|the) (?:\w+ ){1,3}(?:is|are|looks?|seems?) (?:\w+ )?(?:filthy|dirty|disgusting|terrible|awful|ugly|embarrassing|a mess|unsafe|dangerous)\b|\bcomplain(?:s|ed|ing)? about\b", re.I)
WANTS_RE = re.compile(r"\b(?:we|they|our \w+) (?:\w+ )?(?:need|want|seek|require|are looking|are seeking|are hiring|would like)\b|\b(?:looking for|seeking|request for|requesting|wanted|bids? (?:for|due|open)|now accepting)\b", re.I)   # they ask for it, and do not only name it
SAVES_RE = re.compile(r"\bsave (?:your|the) (?:\w+ )?(?:company|business|team|office|shop|money)\b|\bsaves? (?:you )?(?:a lot of |lots of )?money\b|\b(?:a lot|lots) of money\b", re.I)
UNBACKED_RE = re.compile(r"\b(?:licensed|insured|bonded|certified|accredited|award winning|awards?|the best \w+ (?:in|around|near)|number one|top rated|five stars?)\b", re.I)


def service_name(service: str) -> str:
    """The service as a thing that can be named in a sentence, or "" when it was typed as one: "I help cafes with their books"."""
    text = " ".join(str(service or "").split()).rstrip(".!")
    return "" if re.match(r"(?:i|i'm|i’m|we|we're|we’re|my|our)\b", text, re.I) else text


def offer_line(service: str) -> str:
    """One true sentence of what the sender offers, however they typed it."""
    text = " ".join(str(service or "").split()).rstrip(".!")
    if service_name(text):
        return f"We offer {text}."
    if re.match(r"(?:i'm|i’m|i am)\b", text, re.I):
        return "I am" + re.sub(r"^(?:i'm|i’m|i am)", "", text, flags=re.I) + "."
    return re.sub(r"^(?:we're|we’re|we are)\b", "We are", re.sub(r"^i\b(?!')", "We", text, flags=re.I), flags=re.I)[:1].upper() + re.sub(r"^i\b(?!')", "We", text, flags=re.I)[1:] + "."


def need_claims(text: str) -> list[str]:
    """The need claims in ``text``, each once, in order."""
    found = [m.group(0).lower() for m in NEED_CLAIM_RE.finditer((text or "").replace("’", "'"))]
    return list(dict.fromkeys(found))


def intent_claims(text: str) -> list[str]:
    """The intent claims in ``text`` (curly apostrophes count as straight ones), each once, in order."""
    found = [m.group(0).lower() for m in INTENT_CLAIM_RE.finditer((text or "").replace("’", "'"))]
    return list(dict.fromkeys(found))


GENERIC_STOP = set(
    """a an the and or but of for to in on at by with from your you we our us i it this that
    is are was be can could would will would like me my their they them as so if about into
    over after before up out just one page send team help happy work works service
    services local next review hi hello""".split()
)


def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text))


def content_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if w not in GENERIC_STOP and len(w) > 2}
