"""Where opportunities come from (2026-12-23). Each source is an official public interface; the register says what we may do.

An adapter turns one source's answer into plain records and nothing else: no database, no clock. ``get_json`` is the only
network call, to the hosts named here, and only ``sync`` (a command, never a page) uses it."""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from gambit.opportunities import awards, tagging
from gambit.opportunities.catalog import a_day
from gambit.opportunities.tagging import Tag
from gambit.opportunities.taxonomy import SHORT_NAMES

Http = Callable[..., Any]   # (url, body=None) -> parsed JSON
HOSTS = frozenset({"api.grants.gov", "boards-api.greenhouse.io", "api.lever.co", "api.ashbyhq.com", "api.smartrecruiters.com"})
MAX_BYTES = 40_000_000
MAX_SECONDS = 150   # for one whole answer; the 40 seconds below are for each wait


class SourceError(RuntimeError):
    """A source could not be read. The message is safe to show and to keep."""


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    decision: str       # approved | restricted | needs_key | needs_permission | deferred | rejected
    use: str            # what we may do, in plain words
    docs: str
    notice: str = ""    # words the source requires us to show


SOURCES = (
    Source("grants_gov", "Grants.gov", "approved", "Search and show federal funding notices.", "https://www.grants.gov/api/api-guide",
           "This product uses the Grants.gov API but is not endorsed or certified by the U.S. Department of Health and Human Services."),
    Source("greenhouse", "Greenhouse job boards", "restricted", "Published jobs: short quotes, with a link to the employer's posting.", "https://developers.greenhouse.io/job-board.html"),
    Source("lever", "Lever job boards", "restricted", "Published jobs: short quotes, with a link to the employer's posting.", "https://github.com/lever/postings-api"),
    Source("ashby", "Ashby job boards", "restricted", "Published jobs: short quotes, with a link to the employer's posting.", "https://developers.ashbyhq.com/docs/public-job-posting-api"),
    Source("smartrecruiters", "SmartRecruiters job boards", "restricted", "Published jobs: short quotes, with a link to the employer's posting.", "https://developers.smartrecruiters.com/docs/customer-overview"),
    Source("nsf_reu", "NSF directory of undergraduate research sites", "rejected", "NSF asks automated tools to keep out of it, so we link to it instead.", "https://www.nsf.gov/funding/initiatives/reu/search"),
    Source("university_feeds", "University job feeds", "needs_permission", "Many universities publish one, but their robots.txt asks tools to stay out. Each can allow us.", "https://www.robotstxt.org/robotstxt.html"),
    Source("usajobs", "USAJOBS", "needs_key", "Federal science jobs. Needs a free key.", "https://developer.usajobs.gov/"),
    Source("sam_gov", "SAM.gov", "needs_key", "Research contracts. Needs a key.", "https://open.gsa.gov/api/get-opportunities-public-api/"),
    Source("sbir", "SBIR.gov", "deferred", "Small business research funding. The interface refused us on 2026-12-23.", "https://www.sbir.gov/api"),
)
BY_KEY = {s.key: s for s in SOURCES}

# Employers whose own public board was read and identified on 2026-12-23: (system, board, name).
BOARDS: tuple[tuple[str, str, str], ...] = tuple(tuple(x.split(":")) for x in """
greenhouse:recursionpharmaceuticals:Recursion|greenhouse:ginkgobioworks:Ginkgo Bioworks|greenhouse:flatironhealth:Flatiron Health|greenhouse:calicolabs:Calico
greenhouse:arcinstitute:Arc Institute|greenhouse:altoslabs:Altos Labs|greenhouse:generatebiomedicines:Generate Biomedicines|greenhouse:xairatherapeutics:Xaira Therapeutics
greenhouse:isomorphiclabs:Isomorphic Labs|greenhouse:chanzuckerberginitiative:Chan Zuckerberg Initiative|greenhouse:natera:Natera|greenhouse:freenome:Freenome
greenhouse:inceptive:Inceptive|greenhouse:dynotherapeutics:Dyno Therapeutics|greenhouse:relaytherapeutics:Relay Therapeutics|greenhouse:valohealth:Valo Health
greenhouse:schrdinger:Schrödinger|greenhouse:neuralink:Neuralink|greenhouse:lilasciences:Lila Sciences|greenhouse:octantbio:Octant Bio|greenhouse:eikontherapeutics:Eikon Therapeutics
greenhouse:pathai:PathAI|greenhouse:manifoldbio:Manifold Bio|greenhouse:noetik:Noetik|greenhouse:profluent:Profluent|greenhouse:twistbioscience:Twist Bioscience
greenhouse:elementbiosciences:Element Biosciences|greenhouse:ultimagenomics:Ultima Genomics|greenhouse:beamtherapeutics:Beam Therapeutics|greenhouse:primemedicine:Prime Medicine
greenhouse:tesseratherapeutics:Tessera Therapeutics|greenhouse:colossalbiosciences:Colossal Biosciences|greenhouse:newlimit:NewLimit|greenhouse:arcadiascience:Arcadia Science
greenhouse:mazetherapeutics:Maze Therapeutics|greenhouse:septerna:Septerna|greenhouse:nurix:Nurix|greenhouse:kymeratherapeutics:Kymera Therapeutics
greenhouse:strandtherapeutics:Strand Therapeutics|ashby:insitro:insitro|ashby:benchling:Benchling|ashby:absci:Absci|ashby:chaidiscovery:Chai Discovery|ashby:cradlebio:Cradle
ashby:formationbio:Formation Bio|ashby:owkin:Owkin|ashby:axiombio:Axiom Bio|ashby:latentlabs:Latent Labs|ashby:cuspai:CuspAI|ashby:trilobio:Trilobio
smartrecruiters:CERN:CERN|smartrecruiters:ScrippsResearch:Scripps Research|smartrecruiters:LGCGroup:LGC|smartrecruiters:Lonza:Lonza|smartrecruiters:AbbVie@us:AbbVie
smartrecruiters:Eurofins@us:Eurofins|greenhouse:thealleninstitute:Allen Institute for AI|greenhouse:biohub:Biohub|greenhouse:generalproximity:General Proximity|ashby:astera:Astera Institute
lever:enveda:Enveda|lever:synthego:Synthego|lever:convergentresearch:Convergent Research|lever:metr:METR
""".replace("\n", "|").split("|") if x.strip())


def _host(url: Any) -> str:
    """The host a browser would open, or "" when the address is not plain https or could be read two ways."""
    raw = str(url or "")
    front = re.match(r"https://([^/?#]*)", raw)
    if front is None or re.search(r"[\s\\\x00-\x1f]", raw.split("?")[0]) or "@" in front[1]:
        return ""
    try:
        parts = urlsplit(raw)
        return (parts.hostname or "").lower() if parts.port in (None, 443) else ""
    except ValueError:
        return ""


class _SameHosts(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: ANN001
        if _host(newurl) not in HOSTS:
            raise SourceError("the source redirected somewhere else")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get_json(url: str, body: dict | None = None, *, tries: int = 3, sleep: Callable[[float], None] = time.sleep) -> Any:
    host = _host(url)
    if host not in HOSTS:
        raise SourceError(f"{host or 'that address'} is not an approved source")
    opener = urllib.request.build_opener(_SameHosts)
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                             headers={"User-Agent": "opportunity-catalogue/1.0", "Accept": "application/json", "Content-Type": "application/json"})
            parts, size, until = [], 0, time.monotonic() + MAX_SECONDS
            with opener.open(request, timeout=40) as answer:
                while piece := answer.read1(1 << 16):
                    parts.append(piece)
                    size += len(piece)
                    if size > MAX_BYTES:
                        raise SourceError(f"{host} sent too much")
                    if time.monotonic() > until:
                        raise SourceError(f"{host} took too long")
            return json.loads(b"".join(parts))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise SourceError(f"{host} answered {e.code}") from None
            wait = str(e.headers.get("Retry-After") or "")
            sleep(min(30.0, float(wait)) if wait.isdigit() else 2.0 ** attempt)
        except (OSError, http.client.HTTPException, ValueError):   # no answer, one cut off, or one that is not JSON
            if attempt == tries - 1:
                raise SourceError(f"{host} could not be read") from None
            sleep(2.0 ** attempt)
    raise SourceError(f"{host} could not be read")


def _link(url: Any) -> str:
    """An employer may point its board at its own careers page: any public https address by name, never a script, a number or a
    machine on somebody's own network."""
    host = _host(url)
    try:
        ipaddress.ip_address(host.strip("[]"))
        named = False
    except ValueError:
        named = bool(re.fullmatch(r"(?:[a-z0-9_-]+\.)+(?:[a-z]{2,}|xn--[a-z0-9-]+)", host)) and not re.search(r"\.(?:local|localhost|internal|lan|home|test|invalid|onion)$", host)
    if not named:
        raise ValueError("no usable link")
    return str(url)


def _iso(value: Any) -> str:
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(value or ""))
    return a_day(m[1]) if m else ""


def _summary(rows: list[tuple[str, str]], skip: Any = ()) -> str:
    for text, strength in rows:
        if strength == "" and text not in skip and len(text) >= 50:
            return tagging._quote(text)
    return next((tagging._quote(t) for t, strength in rows if strength != "head" and t not in skip and len(t) >= 30), "")


def shared_lines(postings: list[tuple[str, list[tuple[str, str]]]]) -> set[str]:
    """Lines a board repeats in at least three of its jobs and 40% of them: the company's words, not the job's. Counted by title, so
    one job posted for three places does not lose its own text."""
    jobs: dict[str, set[str]] = {}
    for title, rows in postings:
        jobs.setdefault(" ".join(title.lower().split()), set()).update(t for t, _ in rows)
    counts = Counter(text for said in jobs.values() for text in said)
    return {t for t, n in counts.items() if n >= max(3, 0.4 * len(jobs))}


_SMART = "https://api.smartrecruiters.com/v1/companies/"
_SMART_LEVEL = {"entry_level": "entry", "mid_senior_level": "experienced", "director": "lead", "executive": "lead"}


def list_smart(http: Http, board: str) -> list[dict[str, Any]]:
    """Every posting one employer lists there. ``board`` may end in "@us" for one country. A list cut short is an error: read as
    whole, it would close every posting that was missing from it."""
    company, _, country = board.partition("@")
    out: list[dict[str, Any]] = []
    while True:
        answer = http(f"{_SMART}{company}/postings?limit=100&offset={len(out)}" + (f"&country={country}" if country else ""))
        rows, total = answer.get("content"), int(answer.get("totalFound") or 0)
        if not isinstance(rows, list):
            raise SourceError("SmartRecruiters sent an answer we could not read")
        out += rows
        if len(out) >= total:
            return out
        if not rows:
            raise SourceError("SmartRecruiters sent only part of the list; nothing was changed")


def _smart_place(where: dict[str, Any]) -> str:
    """"San Diego, CA", "Geneva, Switzerland": a region that only repeats the city, and "United States" after a state, say nothing."""
    city, region = str(where.get("city") or "").strip(), str(where.get("region") or "").strip()
    country = str(where.get("fullLocation") or "").rsplit(",", 1)[-1].strip()
    us = str(where.get("country") or "").lower() == "us"
    return ", ".join(p for p in (city, region if us else "", "" if us and region else country) if p)


def fetch_smart(http: Http, board: str, row: dict[str, Any], today: str) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """One posting: (its facts, its lines). The employer's section about itself is left out."""
    j = http(f"{_SMART}{board.partition('@')[0]}/postings/{row['id']}")
    parts = (j.get("jobAd") or {}).get("sections") or {}
    text = lambda key: (parts.get(key) or {}).get("text") or ""  # noqa: E731
    where, pay = j.get("location") or {}, j.get("compensation") or {}
    period = {"HOURLY": "hour", "MONTHLY": "month", "YEARLY": "year", "ANNUALLY": "year"}.get(str(pay.get("period") or "").upper())
    level = str((j.get("experienceLevel") or {}).get("id") or "")
    raw = {"id": str(j["id"]), "title": j["name"].strip(), "url": j["postingUrl"], "place": _smart_place(where), "posted": _iso(j.get("releasedDate")),
           "work": "remote" if where.get("remote") else "hybrid" if where.get("hybrid") else "", "team": (j.get("department") or {}).get("label") or "", "commitment": (j.get("typeOfEmployment") or {}).get("label") or "",
           "level": _SMART_LEVEL.get(level, ""),
           "pay": (pay["min"], pay["max"], pay.get("currency") or "USD", period, "Pay range set by the employer on the posting") if period and pay.get("min") and pay.get("max") else None}
    rows = tagging.lines(text("jobDescription") + "<h3>Qualifications</h3>" + text("qualifications") + "<h3>Additional information</h3>" + text("additionalInformation"), heads=True)
    raw["deadline"], raw["deadline_quote"] = tagging.closing_in(rows, today)
    raw["intern"] = level == "internship" and tagging.for_a_student(raw["title"], rows)   # some tick the wrong box for a full job
    return raw, rows


def make_smart(org: str, raw: dict[str, Any], rows: list[tuple[str, str]], shared: set[str]) -> dict[str, Any] | None:
    """The record, or None when it is not a science role."""
    return _job("smartrecruiters", org, raw, rows, shared)


def _job(source: str, org: str, raw: dict[str, Any], rows: list[tuple[str, str]], skip: set[str]) -> dict[str, Any] | None:
    """The record for one job, or None when it is not a science or technical role (or not an opening at all)."""
    kind = tagging.role_kind(raw["title"], raw.get("team") or "")
    read = tagging.read_posting(raw["title"], rows, skip, student_role=bool(raw.get("intern"))) if kind else None
    if read is None or (kind == "technical" and not tagging.about_science(read, raw["title"])):
        return None
    place, work, work_quote = raw["place"], raw.get("work") or "", raw.get("work") and "Set by the employer on the posting"
    if not work and re.search(r"\bremote\b", place, re.I):
        work, work_quote = "remote", place
    if not work:
        work, work_quote = tagging.work_in(raw["title"], rows)
    if not work:   # said, though it does not settle which of the other two: shown in its words
        work_quote = next((tagging._quote(t) for t, _ in rows if re.search(r"\b(?:position|role|job) is not remote\b", t, re.I)), "")
    pay = raw.get("pay") or read.pay
    kind = "internship" if raw.get("intern") else tagging.job_type(raw["title"])
    if raw.get("level") and not any(t.facet == "career" for t in read.tags):
        read.tags.append(Tag("career", raw["level"], "stated", "Level set by the employer on the posting"))
    tags = [*read.tags, Tag("applicant", "individual", "stated", "A person applies on the employer's own page.")]
    facts = {"degree": {"least": read.degree[0], "quote": read.degree[1], "firm": read.degree[2], "md": read.takes_md, "of": list(read.doctors)} if read.degree[0] else None, "studying": {"levels": list(read.studying[0]), "quote": read.studying[1]} if read.studying else None, "shut_out": {"who": list(read.shut_out[0]), "quote": read.shut_out[1]} if read.shut_out else None,
             "years": {"least": read.years[0], "quote": read.years[1]} if read.years else None, "years_by_degree": read.by_degree, "year_lines": list(read.year_lines), "degree_wish": {"least": read.degree_wish[0], "quote": read.degree_wish[1]} if read.degree_wish else None, "at_most": {"n": read.at_most[0], "quote": read.at_most[1]} if read.at_most else None, "most_by_degree": read.most_by,
             "limits": [{"kind": k, "quote": q} for k, q in read.limits], "commitment": raw.get("commitment") or "", "team": raw.get("team") or "",
             "through_institution": False, "also": [], "work_quote": work_quote or "", "not_english": tagging.not_english(" ".join(t for t, _ in rows)), "pay_quote": pay[4] if pay else "", "pay_lines": list(read.pay_lines) if not raw.get("pay") else [], "pay_spans": bool(raw.get("pay_spans") or not raw.get("pay") and len(read.pay_lines) > 1), "deadline_quote": raw.get("deadline_quote") or ""}
    kept = [t for t, strength in rows if strength != "head" and t not in skip]
    # a line a fact was read from is kept with the text even when it was a heading or the employer's own words, so it can be checked
    proof = [facts["work_quote"], facts["pay_quote"], *facts["pay_lines"], *facts["year_lines"], facts["deadline_quote"], *(x["quote"] for x in facts["limits"]), *((facts[k] or {}).get("quote", "") for k in ("degree", "years", "shut_out", "studying", "at_most", "degree_wish"))]
    lines = {tagging._quote(t): t for t, _ in rows}
    kept += [lines[q] for q in dict.fromkeys(proof) if q in lines and lines[q] not in set(kept)]
    return {"source": source, "external_id": raw["id"], "type": kind, "title": " ".join(raw["title"].split()), "org": org, "url": _link(raw["url"]),
            "place": place, "states": sorted(tagging.states_in(place)), "work": work, "posted": raw.get("posted") or "", "deadline": raw.get("deadline") or "",
            "source_status": "open", "pay_min": pay[0] if pay else None, "pay_max": pay[1] if pay else None, "pay_currency": pay[2] if pay else "",
            "pay_period": pay[3] if pay else "", "award_min": None, "award_max": None, "summary": _summary(rows, skip),
            "body": "\n".join(kept)[:30_000], "facts": facts, "tags": tags}


def _greenhouse(j: dict[str, Any]) -> tuple[dict[str, Any], str]:
    ranges = [(p["min_cents"] / 100, p["max_cents"] / 100, p.get("currency_type") or "USD") for p in j.get("pay_input_ranges") or []
              if all(isinstance(p.get(k), (int, float)) and 0 < p[k] < 1e9 for k in ("min_cents", "max_cents"))]
    top = max((r[1] for r in ranges), default=0)
    period = "hour" if 7 <= top < 1000 else "year" if 10_000 <= top <= 2_000_000 else ""   # the feed gives amounts without a period
    return ({"pay": (min(r[0] for r in ranges), top, ranges[0][2], period, "Pay range set by the employer on the posting") if period and len({r[2] for r in ranges}) == 1 else None,
             "pay_spans": len(set(ranges)) > 1,
             "id": str(j["id"]), "title": j["title"].strip(), "url": re.sub(r"^http://", "https://", j["absolute_url"]), "place": (j.get("location") or {}).get("name") or "",
             "posted": _iso(j.get("first_published")), "deadline": _iso(j.get("application_deadline")),
             "team": ", ".join(d["name"] for d in j.get("departments") or [] if d.get("name"))}, tagging.unescape(j.get("content") or ""))


def _lever(j: dict[str, Any]) -> tuple[dict[str, Any], str]:
    c, pay = j.get("categories") or {}, j.get("salaryRange") or {}
    period = {"per-hour-wage": "hour", "per-year-salary": "year", "per-month-salary": "month"}.get(pay.get("interval") or "")
    html = (j.get("description") or "") + "".join(f"<h3>{x.get('text') or ''}</h3><ul>{x.get('content') or ''}</ul>" for x in j.get("lists") or []) + (j.get("additional") or "")
    return ({"id": str(j["id"]), "title": j["text"].strip(), "url": j["hostedUrl"], "place": "; ".join(c.get("allLocations") or [c.get("location") or ""]),
             "work": {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite"}.get(str(j.get("workplaceType") or "").lower(), ""),
             "posted": datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).date().isoformat() if j.get("createdAt") else "",
             "team": c.get("department") or c.get("team") or "", "commitment": c.get("commitment") or "",
             "pay": (pay["min"], pay["max"], pay.get("currency") or "USD", period, "Pay range set by the employer on the posting") if period and pay.get("min") and pay.get("max") else None}, html)


def _ashby(j: dict[str, Any]) -> tuple[dict[str, Any], str]:
    text = str((j.get("compensation") or {}).get("scrapeableCompensationSalarySummary") or "")
    pay = tagging.pay_in([(f"Salary {text}", "")]) if text else None
    places = [j.get("location") or "", *(x.get("location") or "" for x in j.get("secondaryLocations") or [])]
    kind = {"FullTime": "Full time", "PartTime": "Part time", "Intern": "Internship", "Contract": "Contract", "Temporary": "Temporary"}
    return ({"id": str(j["id"]), "title": j["title"].strip(), "url": j["jobUrl"], "place": "; ".join(p for p in places if p),
             "work": {"Remote": "remote", "Hybrid": "hybrid", "OnSite": "onsite"}.get(j.get("workplaceType") or "", "remote" if j.get("isRemote") else ""),
             "posted": _iso(j.get("publishedAt")), "team": j.get("department") or "", "commitment": kind.get(j.get("employmentType") or "", ""),
             "pay": (*pay[:4], f"Pay range set by the employer: {text}") if pay else None}, j.get("descriptionHtml") or "")


_BOARD = {"greenhouse": ("https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true&pay_transparency=true", _greenhouse),
          "lever": ("https://api.lever.co/v0/postings/{}?mode=json", _lever),
          "ashby": ("https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true", _ashby)}


class Board(NamedTuple):
    records: list[dict[str, Any]]   # the science roles, one for each job
    listed: int
    skipped: int                    # not a science role
    bad: int                        # could not be read
    unread: list[str]               # their ids: still listed there, so never closed
    left_out: list[str]             # ids of the ones that are not a science role


def read_board(http: Http, system: str, board: str, org: str, today: str = "", held: Mapping[str, str] | None = None) -> Board:
    """One employer's published jobs. ``held`` is the id each posting is already kept under (see ``merge_places``)."""
    url, adapt = _BOARD[system]
    answer = http(url.format(board))
    jobs = answer if isinstance(answer, list) else answer.get("jobs")
    if not isinstance(jobs, list):
        raise SourceError(f"{system} sent an answer we could not read")
    jobs = [j for j in jobs if not (isinstance(j, dict) and j.get("isListed") is False)]
    read, unread = [], []
    for j in jobs:
        if not isinstance(j, dict) or not j.get("id"):
            raise SourceError(f"{system} sent a posting without an id; nothing was changed")
        try:
            raw, html = adapt(j)
            rows = tagging.lines(html, heads=True)
            if today and not raw.get("deadline"):
                raw["deadline"], raw["deadline_quote"] = tagging.closing_in(rows, today)
            read.append((raw, rows))
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            unread.append(str(j["id"]))
    skip = shared_lines([(raw["title"], rows) for raw, rows in read])
    out, left_out = [], []
    for raw, rows in read:
        try:
            job = _job(system, org, raw, rows, skip)
        except ValueError:
            unread.append(raw["id"])
            continue
        if job is None:
            left_out.append(raw["id"])
        else:
            out.append(job)
    return Board(merge_places(out, held), len(jobs), len(left_out), len(unread), unread, left_out)


def _phrases(text: str) -> frozenset[tuple[str, ...]]:
    words = re.findall(r"\w+", text.lower())
    return frozenset(tuple(words[i:i + 5]) for i in range(max(1, len(words) - 4)))


def _lead(group: list[dict[str, Any]], held: Mapping[str, str], named: set[str], taken: set[str]) -> tuple[int, str]:
    """(which posting leads, the id the job is kept under). A job keeps the id the catalogue knows it by, so one a person saved
    stays the same when a place is added, and when the place it was first posted for is filled."""
    for n, r in enumerate(group):
        if held.get(r["external_id"]) == r["external_id"]:
            return n, r["external_id"]
    for n, r in enumerate(group):
        old = held.get(r["external_id"])
        if old and old not in named and old not in taken:
            return n, old
    return 0, group[0]["external_id"]


def merge_places(records: list[dict[str, Any]], held: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """One employer posting the same job for several places is one opportunity with several places: same title and type, and 80%
    of the shorter one's five-word phrases in the other. On 2026-12-23 real repeats shared 82% or more and different jobs with
    the same title 65% or less. When the pay differs by place, the first place's pay is kept with the others beside it."""
    groups: list[tuple[list[dict[str, Any]], frozenset]] = []
    for rec in sorted(records, key=lambda r: (len(r["external_id"]), r["external_id"])):
        own = _phrases(rec["body"])
        group = next((g for g, text in groups if g[0]["title"].lower() == rec["title"].lower() and g[0]["type"] == rec["type"] and len(text & own) >= 0.8 * min(len(text), len(own))), None)
        if group is None:
            groups.append(([rec], own))
        else:
            group.append(rec)
    named, taken, out = {r["external_id"] for r in records}, set(), []
    for group, _ in groups:
        n, kept_as = _lead(group, held or {}, named, taken)
        taken.add(kept_as)
        first = group[n]
        first["facts"]["ids"] = [r["external_id"] for r in group]
        for rec in group[:n] + group[n + 1:]:
            _add_place(first, rec)
        first["external_id"] = kept_as
        out.append(first)
    return out


def _add_place(first: dict[str, Any], rec: dict[str, Any]) -> None:
    pay = [rec[k] for k in ("pay_min", "pay_max", "pay_currency", "pay_period")]
    if pay != [first[k] for k in ("pay_min", "pay_max", "pay_currency", "pay_period")]:
        first["facts"]["pay_varies"] = True
    first["facts"]["also"].append({"place": rec["place"], "url": rec["url"], "pay": pay if pay[0] or pay[1] else None})
    places = [p.strip() for p in f"{first['place']}; {rec['place']}".split(";") if p.strip()]
    first["place"] = "; ".join(dict.fromkeys(places))
    first["states"] = sorted({*first["states"], *rec["states"]})
    works = [*(first["facts"].get("works") or [first["work"]]), rec["work"]]
    first["facts"]["works"] = [w for w in dict.fromkeys(works) if w]
    first["work"] = first["work"] if first["work"] == rec["work"] else ""
    first["posted"] = max(first["posted"], rec["posted"])


# Grants.gov: the research agencies' notices, and every notice in its science category.
GRANT_SCOPES = ({"agencies": "HHS-NIH11"}, {"agencies": "NSF"}, {"fundingCategories": "ST"})
_API = "https://api.grants.gov/v1/api/"
_APPLICANT = {"21": "individual", "20": "university", "06": "university", "12": "nonprofit", "13": "nonprofit", "23": "small_business", "22": "company",
              "25": "other", **{k: "government" for k in ("00", "01", "02", "04", "05", "07", "08", "11")}}
_ORGANIZATIONS = ("university", "nonprofit", "small_business", "company", "government")
_FACULTY = re.compile(r"early[- ]career|new investigator|early[- ]stage investigator|young faculty|faculty early|new innovator|early independence", re.I)
_NIH_PARTS = tuple(sorted({short for name, short in SHORT_NAMES.items() if name.startswith("National") and short.startswith("N") and short not in ("NIH", "NSF", "NOAA", "NIST", "NRL") and " " not in short}, key=len, reverse=True))
_PART_FIELDS = {"NCI": "cancer", "NIAID": "immunology", "NIMH": "behavioral_science", "NIDA": "behavioral_science", "NIAAA": "behavioral_science", "NINDS": "neuroscience", "NIA": "physiology", "NHLBI": "physiology", "NIDDK": "physiology",
                "NIEHS": "toxicology", "NHGRI": "genomics", "NIBIB": "biomedical_engineering", "NICHD": "physiology"}
_CITIZEN = re.compile(r"\b(U\.?S\.?|United States) (citizens?|nationals?)\b|permanent residents?\b", re.I)
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_AGENCY = {"HHS-NIH11": "National Institutes of Health", "NSF": "National Science Foundation"}
# Names Grants.gov writes in a form a person would not know. The rest are kept, with their department in front when they need it.
_PLAIN_NAMES = {"NASA Headquarters": "NASA", "National Aeronautics and Space Administration": "NASA", "DOC NOAA - ERA Production": "National Oceanic and Atmospheric Administration",
                "Dept of the Army -- Materiel Command": "US Army Materiel Command", "Air Force -- Research Lab": "Air Force Research Laboratory", "Geological Survey": "US Geological Survey",
                "Advanced Research Projects Agency Energy": "Department of Energy, ARPA-E", "Defense Health Agency Contracting Activity - DHACA": "Defense Health Agency", "NSWC Dahlgren": "Naval Surface Warfare Center Dahlgren",
                "NSWC CRANE - N00164": "Naval Surface Warfare Center Crane", "NAVAIR": "Naval Air Systems Command", "ACC-APG-Detrick": "US Army Contracting Command, Fort Detrick",
                "Fish and Wildlife Service": "US Fish and Wildlife Service", "U.S. Dept. of Treasury RESTORE Act Program": "Department of the Treasury, RESTORE Act Program"}
_KNOWN_ALONE = re.compile(r"\b(Department|National|NASA|DARPA|Administration|Agency|Air Force|Army|Naval|Navy|US|U\.S\.|Bureau)\b")


def agency_name(data: dict[str, Any], hit: dict[str, Any]) -> str:
    """Never the notice's own "agencyName", which is sometimes the member of staff who posted it (2026-12-23 audit)."""
    if hit.get("agencyCode") in _AGENCY:
        return _AGENCY[hit["agencyCode"]]
    one = lambda v: " ".join(tagging.unescape(str(v or "")).split())  # noqa: E731
    name, top = one((data.get("agencyDetails") or {}).get("agencyName") or hit.get("agency")), one((data.get("topAgencyDetails") or {}).get("agencyName"))
    name = re.sub(r"^U\.S\. (?=National)", "", _PLAIN_NAMES.get(name, name)).replace(" - ", ", ")
    top = top.split(" - ")[0]
    return f"{top}, {name}" if name and top and top != name and not _KNOWN_ALONE.search(name) else name


# Kinds of applicant named in the notice's own eligibility text, for the many that only tick "Others".
_KINDS = {"university": r"\binstitutions? of higher education\b|\bIHEs?\b|\b(?:colleges|universities)\b", "nonprofit": r"\bnon-?profits?\b|\bnot-for-profit\b", "small_business": r"\bsmall business(?:es)?\b",
          "company": r"\bfor-profit (?:organizations?|firms?|entit\w+|compan\w+)|\bcommercial (?:organizations?|firms?|entit\w+)|\bindustrial (?:organizations?|firms?)", "government": r"\btribal governments?\b|\b(?:state|local) governments?\b|\bstate, local\b"}
_MAY = re.compile(r"\beligible (?:applicants|entities|organizations)\b|\bmay (?:only )?(?:be )?(?:submit|apply)|\bseeks? (?:proposals|applications) from\b|\bopen (?:only )?to\b|\bto be submitted only by\b|\bare eligible\b|\bapplicants (?:are|include|may be)\b", re.I)
_MAY_NOT = re.compile(r"\bnot (?:be )?eligible\b|\bineligible\b|\bmay not\b|\bnot (?:permitted|allowed)\b", re.I)


def applicants_in(text: str) -> dict[str, str]:
    """kind -> the sentence that names it as one that may apply. "By the following:" goes on with its list to the next heading."""
    found: dict[str, str] = {}
    listing = section = False
    for part in re.split(r"(?<=[.!?])\s+|\s(?=-\s?[A-Z])|\s(?=\*[A-Z])", re.sub(r"\b(U)\.(S)\.", "\\1\u2024\\2\u2024", text)):   # "U.S." does not end a sentence
        part = part.replace("\u2024", ".")
        section = bool(re.search(r"\bthe following:|\bas follows\b", part)) and bool(_MAY.search(part)) or section and not part.startswith("*")
        listing = bool(_MAY.search(part)) or section or (listing and part.startswith("-"))
        if listing and not _MAY_NOT.search(part):
            for kind, rule in _KINDS.items():
                if re.search(rule, part, re.I):
                    found.setdefault(kind, tagging._quote(part))
    return found
_TRIAL = re.compile(r"\(?[^()]{0,40}\bclinical trials? (not allowed|optional|required)\)?\.?", re.I)   # an NIH label on every notice, not a subject
_LABELS = re.compile(f"{tagging.INSTITUTES.pattern}|(?i:{_TRIAL.pattern})")
# Words that name a person as the *applicant*. "An individual may serve as the PI" is about who leads the work, not who may apply.
_ANYONE = re.compile(r"\bany (entity|organization|person) or individual (may|can|is eligible to) (apply|submit)|\b(any )?individuals? (may|can|are eligible to) (apply|submit)\b|"
                     r"\beligible applicants (are|include|may be)\b[^.]{0,260}\bindividuals\b(?! as (legal|business) entit)", re.I)
_NOT_ANYONE = re.compile(r"\bnot\b|\bPD/?PI\b|principal investigator|senior personnel|\bserve as\b|skills, knowledge|his/her organization", re.I)


def list_grants(http: Http, page: int = 1000) -> dict[str, dict[str, Any]]:
    """Every notice in our three lists. A list that is empty or stops early is an error: read as whole, it would close every
    notice that was missing from it."""
    found: dict[str, dict[str, Any]] = {}
    for scope in GRANT_SCOPES:
        start = 0
        while True:
            answer = http(_API + "search2", {"rows": page, "startRecordNum": start, "keyword": "", "oppStatuses": "posted|forecasted", **scope})
            data = answer.get("data") or {}
            if answer.get("errorcode") or not isinstance(data.get("oppHits"), list):
                raise SourceError("Grants.gov sent an answer we could not read")
            found.update({str(h["id"]): h for h in data["oppHits"]})
            start += len(data["oppHits"])
            if not start:
                raise SourceError("Grants.gov answered with no notices for one of its lists; nothing was changed")
            if start >= int(data.get("hitCount") or 0):
                break
            if not data["oppHits"]:
                raise SourceError("Grants.gov sent only part of the list; nothing was changed")
    return found


def _us_date(value: Any) -> str:
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", str(value or "").strip())
    return a_day(f"{m[3]}-{m[1]}-{m[2]}") if m else ""


def listed_dates(hit: dict[str, Any]) -> tuple[str, str]:
    """(closing day, status), always from the list, which is read every time."""
    return _us_date(hit.get("closeDate")), "forecast" if hit.get("oppStatus") == "forecasted" else "open"


def _planned(value: Any) -> str:
    """A planned day of a forecast: "Nov 09, 2026 12:00:00 AM EST"."""
    m = re.match(r"([A-Z][a-z]{2}) (\d\d), (\d{4})", str(value or ""))
    return a_day(f"{m[3]}-{_MONTHS.index(m[1]) + 1:02}-{m[2]}") if m and m[1] in _MONTHS else ""


def _money(value: Any) -> float | None:
    raw = str(value or "").replace(",", "")
    return float(raw) if re.fullmatch(r"\d+(\.\d+)?", raw) and float(raw) > 0 else None


def fetch_grant(http: Http, hit: dict[str, Any]) -> dict[str, Any]:
    """What one notice's own page says, only the parts we read."""
    data = (http(_API + "fetchOpportunity", {"opportunityId": int(hit["id"])}) or {}).get("data") or {}
    part = data.get("synopsis") or data.get("forecast")
    if not isinstance(part, dict):
        raise ValueError("no notice")
    return {"synopsis": part, **{k: data.get(k) for k in ("agencyDetails", "topAgencyDetails")}}


_NO_CALL = re.compile(r"\bthis is a request for information\b|\bconducting a sources sought\b|\b(?:request for information|sources sought)\b.{0,40}\bonly\b|\bfor information and planning purposes\b", re.I)
_NO_CALL_TITLE = re.compile(r"\brequests? for information\b|\bsources sought\b|\bRFI\b", re.I)


def make_grant(hit: dict[str, Any], data: dict[str, Any]) -> dict[str, Any] | None:
    """The record, from the notice's line in the list (title, dates, status) and what its page said. None for a request for information:
    nobody can win one."""
    part = data["synopsis"]
    org = agency_name(data, hit)
    if not org:
        raise ValueError("no agency")
    title = " ".join(tagging.unescape(hit["title"]).split())
    rows = tagging.lines(tagging.unescape(part.get("synopsisDesc") or part.get("forecastDesc") or ""))
    nih = org == _AGENCY["HHS-NIH11"]
    institute = re.search(rf"\b({'|'.join(_NIH_PARTS)})\b", title) if nih else None
    if _NO_CALL_TITLE.search(title) or any(_NO_CALL.search(t) for t, _ in rows):
        return None
    # what NIH prints on every notice, and who pays, is passed over in reading and stays in the quote
    hits, first = tagging.term_hits(rows, _TRIAL.sub(" ", title), _LABELS), tagging.term_hits(rows[:3], blank=_LABELS)
    tags = [Tag("discipline" if key in tagging_disciplines else "skill", key, strength, title if strength == "title" else quote) for key, (strength, quote, n) in hits.items()
            if (key not in tagging_disciplines or strength == "title" or n >= 2 or key in first)
            and not (key == "clinical_research" and re.search(r"clinical trial not allowed", title, re.I))]
    if re.search(r"clinical trials? required", title, re.I) and not awards.find(title, "", org) and not any(t.value == "clinical_research" for t in tags):
        tags.append(Tag("discipline", "clinical_research", "stated", title))   # a trial has to be run; on a career award it says only that one may be
    codes = {str(a.get("id")): str(a.get("description") or "") for a in part.get("applicantTypes") or [] if isinstance(a, dict)}
    eligibility = " ".join(t for t, _ in tagging.lines(tagging.unescape(part.get("applicantEligibilityDesc") or "")))
    # "Unrestricted" comes with "subject to the notice's own rules": it is never read as "a person can apply" by itself
    who = {k: codes["99"] for k in (*_ORGANIZATIONS, "other")} if "99" in codes else {}
    for code, words in codes.items():
        if code in _APPLICANT:
            who.setdefault(_APPLICANT[code], words)
    if set(who) <= {"other"}:   # only "Others" ticked: the text says who
        who = {**applicants_in(eligibility), **who}
    said = next((t for t in re.split(r"(?<=[.!?])\s+", eligibility) if _ANYONE.search(t) and not _NOT_ANYONE.search(t)), "")
    if said:
        who["individual"] = said
    award = awards.find(title, eligibility, org)
    own = awards.by_person(f"{eligibility} {' '.join(t for t, _ in rows)}")
    if own or (award and award.submits == "person"):
        who["individual"] = own or award.words
    tags += [Tag("applicant", k, "stated", tagging._quote(v)) for k, v in who.items()]
    instruments = {str(i.get("id")) for i in part.get("fundingInstruments") or [] if isinstance(i, dict)}
    known = {"fellowship": "fellowship", "career": "career_award", "training": "training"}.get(award.kind if award else "", "")
    kind = (known or "fellowship" if known or re.search(r"\bfellowships?\b", title, re.I) and not award else "challenge" if re.search(r"\b(prize|challenge)\b", title, re.I)
            else "training" if re.search(r"\b(T32|T34|T35|T15|R25|training (grant|program))\b", title, re.I) else "contract" if instruments == {"PC"} else "grant")
    if institute and not any(t.facet == "discipline" for t in tags) and institute[1] in _PART_FIELDS:   # "NCI Pathway to Independence Award": the institute is the subject
        tags.append(Tag("discipline", _PART_FIELDS[institute[1]], "stated", title))
    levels = award.careers if award and award.careers else ("faculty",) if _FACULTY.search(title) else awards.trains(title) if kind == "training" else ()
    tags += [Tag("career", stage, "stated", title) for stage in levels]
    rules = [t for t in [*(t for t, _ in rows), *re.split(r"(?<=[.!?])\s+", eligibility)] if _CITIZEN.search(t) and not re.search(r"\bnon-", t, re.I)]
    number = str(hit.get("number") or "")
    whole = "\n".join([*(t for t, _ in rows), eligibility])
    closed, closed_line = awards.closed_to(title, whole)
    ends, _ = listed_dates(hit)
    runs = (date.fromisoformat(ends) - date.fromisoformat(_us_date(hit.get("openDate")))).days if ends and _us_date(hit.get("openDate")) else 0
    facts = {"degree": None, "years": None, "limits": [{"kind": "citizen", "quote": tagging._quote(r)} for r in dict.fromkeys(rules)][:1], "shut_out": None, "commitment": "", "team": "", "also": [],
             "through_institution": bool(award and award.submits in ("university", "company")) or bool(who) and "individual" not in who and "99" not in codes,
             "award": {"key": award.key, "submits": award.submits, "words": award.words, "short": award.short, "whom": award.whom, "needs": award.needs, "careers": list(award.careers), "citizen": award.citizen, "link": award.link} if award else None,
             # an NIH programme notice stays open for years with several due dates in each, and so does any notice that runs for more than
             # a year: the day it ends is not the day to act on (science audit 2, N9)
             # NSF lists the next due date, and most of its programs repeat; what it says of its dates is kept in its words (science audit 3, R4)
             "dates_said": tagging._quote(" ".join(t for t, _ in tagging.lines(tagging.unescape(part.get("responseDateDesc") or "")))),
             "many_dates": "next" if org == _AGENCY["NSF"] and ends else "several" if nih and re.match(r"PA[RS]?-", number) and awards.usual_dates(title) else "maybe" if nih and re.match(r"PA[RS]?-", number) or runs > 400 else "",
             "usual_dates": awards.usual_dates(title) if nih else "", "first_step": awards.first_step(whole, tagging.days_in), "institute": institute[1] if institute else "",
             # a forecast plans two days: when the notice opens, and when applications are due. They are never the same (science audit 2, N1)
             "opens": _planned(part.get("estSynopsisPostingDate")), "due": _planned(part.get("estApplicationResponseDate")), "closed_to": {"kind": closed, "quote": tagging._quote(closed_line)} if closed else None,
             # NIH's own "parent" notices and its director's awards take any health field; a supplement is only for people who hold a grant
             "any_field": nih and bool(re.search(r"\(Parent\b|\bNIH Director's|\bStephen I\. Katz\b", title)) and not re.search(r"\bsupplements?\b|\brevisions?\b|\bchange of\b|\bconference\b", title, re.I),
             "eligibility_quote": tagging._quote(eligibility), "number": hit.get("number") or "", "awards": str(part.get("numberOfAwards") or ""),
             "total": _money(part.get("estimatedFunding")), "instrument": ", ".join(str(i.get("description") or "") for i in part.get("fundingInstruments") or [] if isinstance(i, dict)),
             "work_quote": "", "pay_quote": ""}
    return {"source": "grants_gov", "external_id": str(hit["id"]), "type": kind, "title": title, "org": org,
            "url": f"https://www.grants.gov/search-results-detail/{int(hit['id'])}", "place": "", "states": [], "work": "", "posted": _us_date(hit.get("openDate")),
            "deadline": listed_dates(hit)[0], "source_status": listed_dates(hit)[1], "pay_min": None, "pay_max": None,
            "pay_currency": "", "pay_period": "", "award_min": _money(part.get("awardFloor")), "award_max": _money(part.get("awardCeiling")),
            "summary": _summary(rows), "body": "\n".join(t for t, _ in rows)[:30_000], "facts": facts, "tags": tags}


tagging_disciplines = frozenset(t.key for t in tagging.DISCIPLINES)
