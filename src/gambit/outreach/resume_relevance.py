"""Owner-local résumé review. Match saved wording only, without a network request or an AI call."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from gambit.outreach.resume_reader import Excerpt, MAX_EXCERPT_CHARS, MIN_EXCERPT_WORDS
from gambit.outreach.textrules import content_tokens

_COMMON = {"experience", "work", "working", "team", "business", "services", "service", "skills",
           "provided", "company", "including", "using", "years", "www", "com", "org", "net", "https", "http"}
_CONTACT = re.compile(r"@|https?://|www\.|(?:\d[\s().+-]*){9}", re.I)


def _terms(text: str) -> set[str]:
    return {word for word in content_tokens(text) - _COMMON if word.isalpha()}


def _sources(profile: dict, services: list[dict], sender: dict) -> list[tuple[str, set[str]]]:
    sources = []
    for service in services:
        if service.get("status") != "active":
            continue
        fields = [service.get(k) or "" for k in ("name", "description", "included")]
        fields.extend(service.get("specialties") or [])
        fields.extend(service.get("keywords") or [])
        sources.append((service["name"], _terms(" ".join(fields))))
    customers = profile.get("customers") or {}
    audience = (customers.get("custom") or []) + (customers.get("categories") or [])
    sources.append(("Ideal customers", _terms(" ".join(audience).replace("_", " "))))
    sources.append(("Business profile", _terms(profile.get("about") or "")))
    site = sender.get("profile") or {}
    url = sender.get("website") or ""
    try:
        host = urlsplit(url if "://" in url else "//" + url).hostname or ""
    except ValueError:
        host = ""
    website = [host.rpartition(".")[0], site.get("summary") or "", site.get("service") or "", *(site.get("extra_words") or [])]
    sources.append(("Business website", _terms(" ".join(website))))
    return [(label, words) for label, words in sources if words]


def review_resume(resume: dict[str, Any], profile: dict, services: list[dict], sender: dict) -> dict[str, Any]:
    """Annotate existing excerpts and offer exact sentences from the rest of the document."""
    sources = _sources(profile, services, sender)
    text = resume["text"]
    document = _terms(" ".join(line for line in text.splitlines() if not _CONTACT.search(line)))
    matches = [(label, sorted(words & document)) for label, words in sources if words & document]
    rows = [dict(row) for row in resume["excerpts"]]
    seen = {row["text"] for row in rows}
    all_words = set().union(*(words for _, words in sources))
    # Long paragraphs are split at sentence boundaries. Never truncate a claim to make it fit.
    if matches:
        for line in re.finditer(r"[^\r\n]+", text):
            if _CONTACT.search(line[0]):
                continue
            for sentence in re.finditer(r"\S.*?(?:[.!?](?=\s|$)|$)", line[0]):
                value = sentence[0].rstrip()
                if (value in seen or len(value) > MAX_EXCERPT_CHARS or len(value.split()) < MIN_EXCERPT_WORDS
                        or not (_terms(value) & all_words)):
                    continue
                start = line.start() + sentence.start()
                end = start + len(value)
                if any(start < row["end"] and end > row["start"] for row in rows):
                    continue
                excerpt = Excerpt(start, end, value, line[0] if len(line[0]) <= MAX_EXCERPT_CHARS else value)
                rows.append({"id": excerpt.id, "start": start, "end": end, "text": value,
                             "context": excerpt.context, "status": "pending", "passage": True})
                seen.add(value)
    for row in rows:
        words = _terms(row["text"])
        hits = [(label, sorted(tokens & words)) for label, tokens in sources if tokens & words]
        row["relevance"] = sorted(hits, key=lambda hit: -len(hit[1]))
    rows.sort(key=lambda row: (row["status"] != "pending", -sum(len(h[1]) for h in row["relevance"]), row["start"]))
    return {**resume, "excerpts": rows, "matches": matches, "has_sources": bool(sources)}
