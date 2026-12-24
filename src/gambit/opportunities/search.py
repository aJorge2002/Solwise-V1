"""Search the catalogue (2026-12-23): filters that mean one thing, counts that are true, and an order that can be explained.

Within one filter any chosen value will do; different filters must all hold; every topic and every plain word typed must be
there. A posting that does not state a filtered fact is counted apart and shown only when asked. Nothing is relaxed in silence:
when nothing matches, the page offers wider searches and says what each one gives.

The catalogue is read into sets once per version, so filter counts need no query each. Words use SQLite's full text index."""

from __future__ import annotations

import difflib
import json
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

from gambit.opportunities import match
from gambit.opportunities.catalog import Catalog, known_tags, status_on
from gambit.opportunities.degrees import areas
from gambit.opportunities.profile import Profile
from gambit.opportunities.organizations import BIOTECH
from gambit.opportunities.query import _TITLE, STUDY_NAMES, COUNTRIES, looked_for, place_rule, wanted
from gambit.opportunities.taxonomy import BY_KEY, DEGREE_RANK, FACETS, FACET_BY_KEY, FUNDING_TYPES, STATES, TERMS, in_sentence, says

PAGE = 25
SORTS = {"relevance": "Best match", "deadline": "Closing soonest", "newest": "Newest", "fit": "Fits me now", "goals": "Toward my goals"}
CAN_BE_UNSTATED = frozenset({"career", "applicant", "state", "work"})
_NOT_A_FULL_JOB = {"undergraduate", "graduate", "postdoctoral"}   # a job that is for students or postdocs says so; silence means it is not


@dataclass(frozen=True)
class Ask:
    about: tuple[str, ...] = ()                       # topics, all of them
    named: tuple[str, ...] = ()                       # "field:word": within that topic, only those that use the word
    any_field: bool = False                           # with the funder's notices that take any health field
    first: str = ""                                   # "sbir": those notices lead, whatever else fits
    any_topic: bool = False                           # the user chose "at least one topic"
    words: str = ""
    any_word: bool = False                            # no posting has all the words: those with at least one, closest first
    filters: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    place: str = ""
    not_state: tuple[str, ...] = ()                   # US states to leave out
    org: str = ""                                     # one organization, by its exact name
    paid: bool = False
    no_phd: bool = False
    no_degree: bool = False                           # asks for no college degree
    doctor: str = ""                                  # names this professional degree: physician, pharmacist, veterinarian, dentist
    visa: bool = False                                # says it can sponsor a visa
    takes: str = ""                                   # asks for no more than this degree: associate | bachelors | masters
    month: str = ""                                   # closes in this month: "2027-01"
    pay: int = 0                                      # pays at least this many US dollars a year
    sector: str = ""                                  # "biotech": at a biotech, pharma or diagnostics company
    within: int = 0                                   # closes within this many days
    prefer: tuple[str, ...] = ()
    unstated: bool = False
    sort: str = "relevance"
    n: int = PAGE
    text: str = ""                                    # what was typed: orders results, never removes one


@dataclass(frozen=True)
class Option:
    value: str
    label: str
    count: int
    chosen: bool


@dataclass(frozen=True)
class Wider:
    words: str
    ask: Ask          # the search it leads to
    count: int


@dataclass
class Found:
    total: int
    rows: list[dict[str, Any]]
    facets: dict[str, list[Option]]
    unstated: int
    any_topic: int
    ids: list[str]
    any_field: int = 0     # notices that name no field because they take any, and are not in the list
    close: list[dict[str, Any]] = field(default_factory=list)   # not matches: near ones, each with what it "misses"
    steps: int = 0         # sorted by goals: how many, at the top, are a sound next step (match.is_step)


@dataclass
class Index:
    rows: dict[str, dict[str, Any]]
    having: dict[tuple[str, str], frozenset[str]]
    stated: dict[str, frozenset[str]]
    strength: dict[tuple[str, str], str]
    places: frozenset[str]
    everything: frozenset[str] = frozenset()
    today: tuple[str, dict[str, str]] = ("", {})   # (day, id -> status that day)

    def status(self, today: str) -> dict[str, str]:
        if self.today[0] != today:
            self.today = (today, {i: status_on(r, today) for i, r in self.rows.items()})
        return self.today[1]


_building = threading.Lock()
_kept: dict[str, tuple[Any, Index]] = {}


def index(cat: Catalog) -> Index:
    """The catalogue in memory, built once per version. While one page builds it after an update, the others go on with the last
    one: ten visitors at that moment must not build ten copies."""
    version, key = cat.version(), str(cat.path)
    held = _kept.get(key)
    if held and held[0] == version:
        return held[1]
    same_file = held is not None and held[0][0] == version[0]
    if not _building.acquire(blocking=not same_file):
        return held[1]
    try:
        held = _kept.get(key)
        if held and held[0] == version:
            return held[1]
        if len(_kept) > 3:   # one file on a server; tests open many
            _kept.clear()
        made = _build(cat)
        _kept[key] = (version, made)
        return made
    finally:
        _building.release()


# Parts of a place that are no town: what a sentence says with these words is something else
_NO_CITY = frozenset("remote hybrid field onsite on-site europe emea apac global worldwide usa canada home office headquarters various multiple nationwide england scotland".split())


def _build(cat: Catalog) -> Index:
    rows, having, strength, cities = {}, {}, {}, set()
    with closing(cat.connect()) as conn:
        conn.execute("BEGIN")   # records and their tags from the same moment, whatever a sync writes meanwhile
        for r in conn.execute("SELECT id, source, type, title, org, place, work, posted, deadline, source_status, COALESCE(pay_max, pay_min) AS pay_max, pay_currency, pay_period, COALESCE(award_max, award_min) AS award_max, first_seen, last_seen, gone_at, facts, tags FROM opportunities"):
            row = dict(r)
            row["facts"], row["tags"] = json.loads(row["facts"]), known_tags(json.loads(row["tags"]))
            rows[row["id"]] = row
            for t in row["tags"]:
                strength[(row["id"], t["value"])] = t["strength"]
            for part in row["place"].split(";"):
                city = part.split(",")[0].strip()
                if ("," in part or city.lower() not in _NO_CITY) and 3 < len(city) < 30 and re.fullmatch(r"[^\W\d_][\w .'-]+", city) and city not in FACET_BY_KEY["state"].values.values():
                    cities.add(city)
        for r in conn.execute("SELECT id, facet, value FROM tags"):
            if r["id"] in rows:
                having.setdefault((r["facet"], r["value"]), set()).add(r["id"])
        conn.execute("ROLLBACK")
    stated: dict[str, set[str]] = {}
    for (facet, _), ids in having.items():
        stated.setdefault(facet, set()).update(ids)
    return Index(rows, {k: frozenset(v) for k, v in having.items()}, {k: frozenset(v) for k, v in stated.items()}, strength, frozenset(cities), frozenset(rows))


def alive(cat: Catalog, today: str) -> int:
    """How many are open, announced or waiting to be confirmed today."""
    return sum(s != "closed" for s in index(cat).status(today).values())


CLOSE_UP_TO = 10   # near ones are listed only while fewer than this many match, and never more than to here


_SAME = {"lab": ("laboratory", "laboratories"), "laboratory": ("lab", "labs"), "tech": ("technician", "technicians"), "technician": ("tech",), "sr": ("senior",), "jr": ("junior",), "postdoc": ("postdoctoral",), "postdoctoral": ("postdoc",), "rn": ("nurse",),
         "first": ("1st",), "second": ("2nd",), "third": ("3rd",), "1st": ("first",), "2nd": ("second",), "3rd": ("third",)}


def _word(conn: sqlite3.Connection, word: str) -> str:
    """The full text query for one plain word: the word, or what begins with it when no posting has it whole ("postbac")."""
    if word.endswith(" science"):
        return f'"{word[:-2]}" *'   # data science, data scientist
    whole = " OR ".join(f'"{w}"' for w in (word, *_SAME.get(word, ())))   # "lab tech" is a laboratory technician (re-test 3)
    if word in _SAME:
        return whole
    if len(word) < 5 or conn.execute("SELECT 1 FROM words WHERE words MATCH ? LIMIT 1", (whole,)).fetchone():
        return whole
    return whole + " *"


def _pieces(words: str) -> list[str]:
    """The plain words, with a subject that is two words kept as one: "data science" is not data somewhere and science somewhere else (re-test 5)."""
    return re.findall(r"[^\W_]+ science\b|[^\W_]+", re.sub(r"['\u2019]s\b", "", words.lower()))   # "women's health" is about women and health, not about an s


def _word_scores(cat: Catalog, words: str, any_word: bool = False) -> dict[str, float] | None:
    """id -> how well the plain words match, all of them needed unless any will do; None when there are no words to look for."""
    terms = _pieces(words)[:12]
    if not terms:
        return None
    with closing(cat.connect()) as conn:
        sql = "SELECT id, -bm25(words, 0, 8.0, 3.0, 6.0, 1.0) FROM words WHERE words MATCH ?"
        return {r[0]: r[1] for r in conn.execute(sql, ((" OR " if any_word else " AND ").join(f"({_word(conn, t)})" for t in terms),))}


_mentioned: dict[tuple, frozenset[str]] = {}


def mentions(cat: Catalog, named: str) -> frozenset[str]:
    """Ids of the postings that use a narrow word, given as "field:word"."""
    key, _, word = named.partition(":")
    rule = says(key, word)
    if rule is None:
        return frozenset()
    kept = (str(cat.path), cat.version(), named)
    if kept not in _mentioned:
        if len(_mentioned) > 500:
            _mentioned.clear()
        with closing(cat.connect()) as conn:
            _mentioned[kept] = frozenset(r[0] for r in conn.execute("SELECT id, title, body FROM words WHERE words MATCH ?", (looked_for(key, word),)) if rule.search(r[1]) or rule.search(r[2]))
    return _mentioned[kept]


_FILLER = frozenset("a an the and or for in of on to with at by from that this which find show me my give looking want need paid opportunities opportunity jobs job positions position roles role "
                    "research projects involving suitable near preferably ideally funding funded fund grant grants fellowship fellowships internship internships intern interns remote hybrid paid unpaid "
                    "student students entry level industry field fields based program programs project like related science scientific university company".split())


_OWN_DEGREE = re.compile(r"\b(?:an? |my )?(?:m\.?sc?|b\.?sc?|m\.?a|b\.?a|m\.?eng|ph\.?\s?d)\.?(?= (?:degree )?in\b)|\b(?:have|with|got|finished) (?:an? |my )(?:m\.?sc?|b\.?sc?|m\.?a|b\.?a|ph\.?\s?d)\b\.?", re.I)


def _text_scores(cat: Catalog, text: str) -> dict[str, float]:
    """id -> 0 to 1, how close the title, organization and topics are to what was typed. Any word may match; it only orders."""
    text = _OWN_DEGREE.sub(" ", wanted(text))   # "I have an MS in ..." is no reason to put LC-MS first
    terms = [t for t in dict.fromkeys(re.findall(r"[^\W_]+", text.lower())) if t not in _FILLER and len(t) > 1][:12]
    if not terms:
        return {}
    pairs = [f"{a} {b}" for a, b in zip(terms, terms[1:]) if re.search(rf"\b{a}\W+{b}\b", text.lower())]   # "drug discovery" together says more than apart
    with closing(cat.connect()) as conn:
        found = dict(conn.execute("SELECT id, -bm25(words, 0, 10.0, 2.0, 4.0, 0.4) FROM words WHERE words MATCH ?", (" OR ".join(f'"{t}"' for t in (*terms, *pairs)),)).fetchall())
    best = max(found.values(), default=0.0)
    return {i: v / best for i, v in found.items()} if best > 0 else {}


_STRENGTH = {"title": 3.0, "required": 2.0, "stated": 2.0, "preferred": 1.2, "mentioned": 1.0}


def _topic_ids(ix: Index, key: str) -> frozenset[str]:
    return ix.having.get(("discipline" if BY_KEY[key].kind == "discipline" else "skill", key), frozenset())


_DOCTOR_WORDS = {"physician": r"physician|medical doctor|clinician|\bM\.?D\b", "pharmacist": r"pharmac(?:ist|y)|Pharm\.?D", "veterinarian": r"veterinar|\bDVM\b", "dentist": r"dentist|dental|\bDDS\b|\bDMD\b|\bNIDCR\b"}


def for_doctor(row: Mapping[str, Any], kind: str) -> bool:
    """A job that names that degree; an award for people with a clinical doctorate, or one whose title names the profession."""
    if row["source"] == "grants_gov":
        return (row["facts"].get("award") or {}).get("needs") in ("clinical", "dual") or bool(re.search(_DOCTOR_WORDS[kind], row["title"], re.I))
    return kind in ((row["facts"].get("degree") or {}).get("of") or ())


_A_YEAR = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}


def yearly(row: Mapping[str, Any]) -> float | None:
    """The most a job says it pays, in US dollars for a full year; None when it says none, or says it in another money."""
    return row["pay_max"] * _A_YEAR.get(row["pay_period"], 1) if row["pay_max"] and row["pay_currency"] == "USD" else None


def in_biotech(row: Mapping[str, Any]) -> bool:
    return row["org"] in BIOTECH or row["source"] != "grants_gov" and any(t["value"] == "biotechnology" for t in row["tags"])


def in_place(ix: Index, place: str) -> set[str]:
    """Ids of the postings in a place. For a country abroad, a part that names a US state is not there: "Manchester, NH", "Paris, TX"."""
    rule = place_rule(place)
    if place in COUNTRIES and place != "United States":
        return {i for i, r in ix.rows.items() if any(rule.search(part) and not _US_STATE.search(part) for part in r["place"].split(";"))}
    out = {i for i, r in ix.rows.items() if rule.search(r["place"])}
    return out | set(ix.stated.get("state", ())) if place == "United States" else out


_US_STATE = re.compile(rf", (?:{'|'.join(STATES)})\b|\b(?:{'|'.join(re.escape(x) for x in STATES.values())})\b")


def needs_no_degree(row: Mapping[str, Any]) -> bool:
    """A high school diploma is enough, or no degree is named and the title is not one that usually takes one."""
    degree = row["facts"].get("degree")
    return row["source"] != "grants_gov" and bool(degree) and degree["least"] == "school"


def visa_rule(row: Mapping[str, Any]) -> str:
    """"sponsors", "refuses" or "": what a posting says of visas."""
    kinds = {x["kind"] for x in row["facts"].get("limits") or []}
    return "refuses" if "sponsorship" in kinds or "citizen" in kinds else "sponsors" if "sponsors" in kinds else ""


def titled(ix: Index, text: str, status: Mapping[str, str]) -> set[str]:
    """Open ones whose own title is what was typed, or nearly: a real title is always found (design re-check, U2)."""
    said = {w for w in re.findall(r"[^\W_]+", text.lower()) if len(w) > 1}
    if len(said) < 3:
        return set()
    out = set()
    capitals = [c for c in re.findall(r"\b[A-Z][A-Z0-9-]{3,}\b", text) if c not in ("SBIR", "STTR")]   # (those two are a kind of funding many agencies give)
    # "NSF CAREER award": a program is known by the name in capitals in its own title
    if capitals and text != text.upper():
        named = {i for i, r in ix.rows.items() if status[i] != "closed" and any(re.search(rf"\({re.escape(c)}\)", r["title"]) for c in capitals)}
        if 0 < len(named) <= 10:
            return named
    for i, r in ix.rows.items():
        own = {w for w in re.findall(r"[^\W_]+", r["title"].lower()) if len(w) > 1}
        if status[i] != "closed" and said <= own and len(said) >= 0.5 * len(own):
            out.add(i)
    return out if len(out) <= 25 else set()


def not_for_all(row: Mapping[str, Any], today: str) -> bool:
    """A notice few or none can still use: for one named applicant, for those already funded, a plan whose days have passed, or one whose
    required first step is over. It is shown, after what others can use."""
    facts = row["facts"]
    step = facts.get("first_step") or {}
    old = not row["deadline"] and row["posted"] and row["source"] == "grants_gov" and row["posted"] < f"{int(today[:4]) - 3}{today[4:]}"   # asked about, not called open
    return bool(old) or (facts.get("closed_to") or {}).get("kind") in ("one", "holders") or bool(facts.get("due") and facts["due"] < today) or bool(step.get("must") and step["day"] < today)


_PHD = re.compile(r"\bPh\.?\s?D\b|\bpost-?doc", re.I)
_LESS = re.compile(r"\b(BS|BA|B\.S\.|MS|M\.S\.|MSc|bachelor\w*|master\w*|undergraduate)\b", re.I)
_SBIR = re.compile(r"\b(SBIR|STTR)\b|small business (innovation|technology)", re.I)


def asks_for_a_phd(row: Mapping[str, Any]) -> bool:
    degree, award = row["facts"].get("degree"), row["facts"].get("award") or {}
    return bool(degree and degree["least"] in ("phd", "md") and (degree["firm"] or not re.search(r"\bor\b.{0,80}(?:experience|master|bachelor|\bM\.?S|\bB\.?S)", degree["quote"], re.I))) or row["type"] == "postdoc" or award.get("needs") in ("phd", "research", "clinical", "senior", "senior_faculty", "funded", "intramural") or bool(_PHD.search(row["title"]) and not _LESS.search(row["title"]))


@dataclass
class _Narrowed:
    """What a search leaves, before anything is counted or put in order."""
    ix: Index
    status: dict[str, str]
    scores: dict[str, float] | None
    topics: list[str]
    any_of: set[str] | frozenset[str]
    limited: frozenset[str]                       # the filters that are on
    held: Callable[..., set[str]]
    takes_any: frozenset[str]                     # NIH parent notices that would fit but for the topic
    silent: Callable[[str], list[str]]            # which of the filters one posting says nothing about


def _narrow(cat: Catalog, ask: Ask, today: str, only: Iterable[str] | None = None) -> _Narrowed:
    ix = index(cat)
    status = ix.status(today)
    alive = {i for i, s in status.items() if s != "closed"} if only is None else {i for i in only if i in ix.rows}
    scores = _word_scores(cat, ask.words, ask.any_word)
    base = alive if scores is None else alive & scores.keys()
    role = _role(ask.text) if ask.text and only is None and not set(ask.filters.get("type") or ()) & FUNDING_TYPES else set()
    called = {i for i in alive if is_called(role, ix.rows[i])} if len(role) > 1 or role & _TRADES else set()
    if called and scores is not None:   # a job title was typed: it is what the job is called, not words somewhere in its text
        others = [w for w in ask.words.split() if w not in title_said(ask.text)]
        base = alive & (_word_scores(cat, " ".join(others), ask.any_word) or {}).keys() if others else alive
    topics = [k for k in ask.about if k in BY_KEY]
    narrow: dict[str, frozenset[str]] = {}
    for n in ask.named:   # two narrow words of one field: either will do
        key = n.partition(":")[0]
        narrow[key] = narrow.get(key, frozenset()) | mentions(cat, n)
    per_topic = [_topic_ids(ix, k) & narrow[k] if k in narrow else _topic_ids(ix, k) for k in topics]
    any_of = base & frozenset().union(*per_topic) if per_topic else base
    all_of = base.intersection(*per_topic) if per_topic else base
    fits = any_of if ask.any_topic else all_of
    # NIH's parent notices name no field because they take any health field: counted apart, and in the list only when asked
    health = topics and areas([k for k in topics if BY_KEY[k].kind == "discipline"]) & {"life", "social"}
    funding = set(ask.filters.get("type") or ()) & FUNDING_TYPES or ask.filters.get("career")   # a search for jobs is not helped by them
    takes_any = frozenset(i for i in base - fits if ix.rows[i]["facts"].get("any_field")) if health and funding else frozenset()
    if ask.first == "sbir":   # NIH's own small business notices take any health topic, so no word of the topic is in them
        takes_any = frozenset(i for i in (alive - fits if topics or ask.words else takes_any) if ix.rows[i]["facts"].get("any_field") and _SBIR.search(ix.rows[i]["title"]))
    base = fits | takes_any

    # every active limit as (its key, ids that hold, ids that state it at all)
    limits: list[tuple[str, frozenset[str] | set[str], frozenset[str] | set[str]]] = []
    for facet, chosen in ask.filters.items():
        if facet not in FACET_BY_KEY or not chosen:
            continue
        if facet == "status":
            limits.append((facet, {i for i in base if status[i] in chosen}, ix.everything))
        else:
            hold = frozenset().union(*(ix.having.get((facet, v), frozenset()) for v in chosen))
            says = ix.stated.get(facet, frozenset()) if facet in CAN_BE_UNSTATED else ix.everything
            if facet == "career" and set(chosen) <= _NOT_A_FULL_JOB:
                says = says | {i for i in base if ix.rows[i]["type"] in ("research_position", "postdoc")}
            limits.append((facet, hold, says))
    if ask.place:
        limits.append(("place", base & in_place(ix, ask.place), {i for i in base if ix.rows[i]["place"]}))
    if ask.not_state:
        there = frozenset().union(*(ix.having.get(("state", s), frozenset()) for s in ask.not_state))
        limits.append(("not_state", {i for i in base if i not in there}, ix.everything))
    if ask.org:
        limits.append(("org", {i for i in base if ix.rows[i]["org"] == ask.org}, ix.everything))
    if ask.paid:
        states = {i for i in base if ix.rows[i]["pay_max"] or ix.rows[i]["award_max"]}
        limits.append(("paid", states, states))
    if ask.no_phd:
        limits.append(("no_phd", {i for i in base if not asks_for_a_phd(ix.rows[i])}, ix.everything))
    if ask.no_degree:
        limits.append(("no_degree", {i for i in base if needs_no_degree(ix.rows[i])}, {i for i in base if ix.rows[i]["facts"].get("degree") or ix.rows[i]["facts"].get("studying") or ix.rows[i]["source"] == "grants_gov" or match._GRADUATE_TITLE.search(ix.rows[i]["title"])}))
    if ask.doctor:
        limits.append(("doctor", {i for i in base if for_doctor(ix.rows[i], ask.doctor)}, ix.everything))
    if called:
        limits.append(("role", called & base, ix.everything))
    if ask.takes:
        top = DEGREE_RANK[ask.takes]
        asks = {i: (ix.rows[i]["facts"].get("degree") or {}).get("least") for i in base}
        limits.append(("takes", {i for i, d in asks.items() if d and d != "none" and DEGREE_RANK.get(d, 9) <= top and d != "md"}, {i for i, d in asks.items() if d}))
    if ask.month:
        limits.append(("month", {i for i in base if (ix.rows[i]["deadline"] or "").startswith(ask.month)}, {i for i in base if ix.rows[i]["deadline"]}))
    if ask.pay:
        limits.append(("pay", {i for i in base if (yearly(ix.rows[i]) or 0) >= ask.pay}, {i for i in base if yearly(ix.rows[i])}))
    if ask.sector:
        limits.append(("sector", {i for i in base if in_biotech(ix.rows[i])}, ix.everything))
    if ask.visa:
        limits.append(("visa", {i for i in base if visa_rule(ix.rows[i]) == "sponsors"}, {i for i in base if visa_rule(ix.rows[i])}))
    if ask.within:
        last = (date.fromisoformat(today) + timedelta(days=ask.within)).isoformat()
        limits.append(("within", {i for i in base if ix.rows[i]["deadline"] and ix.rows[i]["deadline"] <= last}, {i for i in base if ix.rows[i]["deadline"]}))

    def held(skip: str = "", loose: bool = False) -> set[str]:
        ids = set(base if ask.any_field or skip == "topics" else fits)
        for key, hold, says in limits:
            if key != skip:
                ids = {i for i in ids if i in hold or i not in says} if loose else ids & hold
        return ids
    return _Narrowed(ix, status, scores, topics, any_of, frozenset(k for k, _, _ in limits), held, takes_any, lambda i: [k for k, hold, says in limits if i not in hold and i not in says])


def count(cat: Catalog, ask: Ask, today: str) -> int:
    """How many a search finds, without working out filters, order or matches."""
    return len(_narrow(cat, ask, today).held(loose=ask.unstated))


def run(cat: Catalog, ask: Ask, today: str, me: Profile | None = None, *, only: Iterable[str] | None = None) -> Found:
    me = None if me is None or me.empty else me
    cut = _narrow(cat, ask, today, only)
    ix, status, scores, topics, held = cut.ix, cut.status, cut.scores, cut.topics, cut.held
    typed_title = titled(ix, ask.text, status) if ask.text and only is None else set()
    exact = held() | typed_title
    role, power = set() if set(ask.filters.get("type") or ()) & FUNDING_TYPES else _role(ask.text), "energy" in topics or "energy" in ask.words.split()
    if (len(role) > 1 or role & _TRADES) and exact and not typed_title and not any(is_called(role, ix.rows[i]) for i in exact):
        exact = set()   # a job title was typed and none here has it: those are near ones, not matches (final check, F8)
    loose = held(loose=True) | typed_title if cut.limited else exact
    ids = loose if ask.unstated else exact
    facets: dict[str, list[Option]] = {}
    for f in FACETS:   # a count is how many of these results say it; the ones that do not say are counted apart
        chosen = set(ask.filters.get(f.key) or ())
        pool = held(skip=f.key, loose=ask.unstated) if f.key in cut.limited else ids
        if f.key == "status":
            counts = {v: sum(status[i] == v for i in pool) for v in f.values}
        else:
            counts = {v: len(pool & ix.having.get((f.key, v), frozenset())) for v in f.values}
        options = [Option(v, f.values[v], n, v in chosen) for v, n in counts.items() if n or v in chosen]
        if f.key in ("discipline", "skill", "state"):
            options.sort(key=lambda o: (not o.chosen, -o.count, o.label))
        facets[f.key] = options

    fits: dict[str, match.Fit] = {}
    if me is not None:
        fits = {i: match.compare(ix.rows[i], me) for i in ids}
    picked = [k for k in (*topics, *(ask.filters.get("discipline") or ()), *(ask.filters.get("skill") or ())) if k in BY_KEY]
    best_word = max(scores.values(), default=1.0) or 1.0 if scores else 1.0

    typed = _text_scores(cat, ask.text)
    starting = bool(re.search(r"\bpost-?docs?\b|\b(?:new|recent) grad|\bjust graduated\b|\bno experience\b|\bph\.?d student\b|\bentry level\b", ask.text, re.I))
    near_start = "student" if re.search(r"\b[a-z]+ majors?\b|\bundergrad|\bcollege (?:student|junior|senior|sophomore)", ask.text, re.I) else "first degree" if re.search(r"\b(?:only|just)\b.{0,12}\b(?:bachelor|b\.?s\b|b\.?a\b)", ask.text, re.I) or ask.takes in ("associate", "bachelors") or ask.no_degree else ""
    phase_one = bool(re.search(r"\bphase (?:i|1|one)\b", ask.text, re.I))
    named, rules = [mentions(cat, n) for n in ask.named], [r for n in ask.named if (r := says(*n.partition(":")[::2]))]


    def relevance(i: str) -> float:
        row = ix.rows[i]
        value = sum(_STRENGTH.get(ix.strength.get((i, k), ""), 0.0) for k in picked) + (4.0 * scores.get(i, 0.0) / best_word if scores else 0.0)
        value += 5.0 * typed.get(i, 0.0) + 1.5 * (row["work"] in ask.prefer) + {"open": 0.5, "unconfirmed": -1.0}.get(status[i], 0.0)
        value += sum(1.0 for ids in named if i in ids) + sum(2.0 for rule in rules if rule.search(row["title"])) - 2.0 * _FEW.get((row["facts"].get("award") or {}).get("needs", ""), 0.0)
        value += 0.5 if row["posted"] >= (date.fromisoformat(today) - timedelta(days=45)).isoformat() else 0.0
        value += 12.0 if i in typed_title else 0.0
        value += (3.0 * ("Energy" in row["org"]) - 3.0 * ("Health" in row["org"])) * power   # a clean energy search is not one for NIH
        value += 4.0 * (bool(ask.doctor) and row["source"] == "grants_gov" and bool(re.search(_DOCTOR_WORDS[ask.doctor], row["title"], re.I))) if ask.doctor else 0.0
        if ask.no_phd and (row["facts"].get("degree") or {}).get("least") == "phd":   # "PhD or equivalent experience": allowed, and not what comes first
            value -= 4.0
        if near_start:   # an internship for PhD students is not an undergraduate's, and a first degree does not lead a department (re-test 6)
            takes = (row["facts"].get("studying") or {}).get("levels") or []
            value -= 6.0 * bool(takes and not set(takes) & {"bachelors", "masters"} and near_start == "student") + 4.0 * bool(re.search(r"\b(?:director|head|vp|vice president|chief|principal)\b", row["title"], re.I))
        if starting:   # nobody's first job is running the department
            value -= 3.0 * bool(re.search(r"\b(?:director|head|vp|vice president|chief|principal|lead)\b", row["title"], re.I))
        if phase_one:   # "SBIR phase I" is the first grant, and never the one after it
            value += 4.0 * bool(re.search(r"\bPhase I\b|R43", row["title"])) - 4.0 * bool(re.search(r"\bPhase II|\bReadiness Pilot\b", row["title"]) and "R43" not in row["title"])
        if role:   # the job title that was typed: in the posting's own title it settles the order, and the résumé only refines it
            value += 5.0 * is_called(role, row) + 3.0 * (role <= _title_words(row) and any(k in _title_words(row) for k in picked))
        return value + ((0.2 if ask.text else 0.6) * fits[i].now if i in fits else 0.0)

    again: dict[str, float] = {}
    if fits and ask.sort in ("fit", "goals"):   # one award comes as several notices ("trial required", "trial not allowed"): the first speaks for them all
        seen: dict[str, int] = {}
        for i in sorted(fits, key=lambda i: (-(fits[i].now if ask.sort == "fit" else fits[i].next), not_for_all(ix.rows[i], today), "Parent" not in ix.rows[i]["title"], i)):
            award = ix.rows[i]["facts"].get("award") or {}
            if award.get("submits") in ("person", "sponsor"):
                again[i] = 3.0 * seen.get(award["key"], 0) + 0.5 * len(seen)
                seen[award["key"]] = seen.get(award["key"], 0) + 1
    steps: set[str] = set()
    if fits and me is not None and ask.sort == "goals":   # the first notice of an award speaks for it here too
        first_of: dict[str, str] = {}
        for i in sorted(fits, key=lambda i: (again.get(i, 0.0) - fits[i].next, i)):
            if match.is_step(ix.rows[i], me, fits[i], abroad=bool(ask.place or ask.filters.get("state"))) and not not_for_all(ix.rows[i], today):
                first_of.setdefault((ix.rows[i]["facts"].get("award") or {}).get("key") or i, i)
        steps = set(first_of.values())
    sort = ask.sort if ask.sort in SORTS and (me is not None or ask.sort not in ("fit", "goals")) else "relevance"
    keys = {"relevance": lambda i: (-relevance(i), _back(ix.rows[i]["posted"]), i), "newest": lambda i: (_back(ix.rows[i]["posted"]), i),
            "deadline": lambda i: (ix.rows[i]["deadline"] or "9999", i),
            "fit": lambda i: (again.get(i, 0.0) - fits[i].now, -relevance(i), i), "goals": lambda i: (again.get(i, 0.0) - fits[i].next, -relevance(i), i)}
    # what does not state it always comes after what does, and a notice written for one named applicant after what others can use
    leads = {i for i in ids if _SBIR.search(ix.rows[i]["title"])} if ask.first == "sbir" else set()
    order = sorted(ids, key=lambda i: (i not in steps and bool(steps), i not in exact, not (i in leads and not (power and "Health" in ix.rows[i]["org"]) or power and "Energy" in ix.rows[i]["org"]), i in cut.takes_any, not_for_all(ix.rows[i], today), keys[sort](i)))
    rows = cat.many(order[:max(1, ask.n)])
    for o in rows:
        o["status"], o["fit"], o["unstated"], o["takes_any"] = status[o["id"]], fits.get(o["id"]), o["id"] not in exact, o["id"] in cut.takes_any
        o["step"] = o["id"] in steps
        o["silent"] = cut.silent(o["id"])
    close = []
    if only is None and sort in ("relevance", "fit") and len(ids) < CLOSE_UP_TO and (topics or ask.words or ask.place or ask.visa or ask.pay or ask.sector or ask.takes or ask.month or role or ask.filters.get("career") or ask.filters.get("state") or ask.filters.get("work")):
        near = _near(cat, ask, ix, status, today, ids, typed, CLOSE_UP_TO - len(ids))
        by_id = {o["id"]: o for o in cat.many(i for i, _, _ in near)}
        for i, misses, any_field in near:
            fit = match.compare(ix.rows[i], me) if me is not None else None
            close.append({**by_id[i], "status": status[i], "fit": fit, "unstated": False, "takes_any": any_field, "silent": [], "misses": misses})
    return Found(len(ids), rows, facets, len(loose - exact), len(cut.any_of) if topics and not ask.any_topic else 0, order, len(held(skip="topics", loose=ask.unstated) & cut.takes_any), close, len(steps))


@dataclass(frozen=True)
class _Part:
    """One thing a search asks for: the ids that have it, how much it counts, and what a posting without it is told to be."""
    ids: frozenset[str] | set[str]
    weight: float
    misses: Callable[[str], str]
    subject: bool = False     # what the search is about: a near one must have at least one of these


_FEW = {"dual": 0.6, "intramural": 0.6, "alumni": 0.6, "abroad": 0.6}   # an award for a small group comes after those for everybody at that level
def as_typed(words: str) -> str:
    """Words as a person would write them: "r01" is R01, the award."""
    return " ".join(w.upper() if re.fullmatch(r"[a-z]{1,2}\d{1,2}", w) else w for w in words.split())


_LEVEL_FOR = {"undergraduate": "undergraduates", "graduate": "graduate students", "postdoctoral": "postdocs", "entry": "people starting out", "faculty": "new faculty", "experienced": "experienced people", "lead": "leads"}
_PLACED = {"remote": "remote", "hybrid": "hybrid", "onsite": "on site"}


def _title_words(row: Mapping[str, Any]) -> set[str]:
    return {w for x in re.findall(r"[^\W_]+", row["title"].lower()) for w in (x.removesuffix("s") if x in ("technicians", "nurses", "labs") else x, *_JOINED.get(x, ()), *_SAME.get(x, ()))}


_JOINED = {"histotechnician": ("histology", "technician"), "histotechnologist": ("histology", "technologist"), "cytotechnologist": ("cytology", "technologist"), "programming": ("programmer",)}   # one word for what people type as two


def is_called(role: set[str], row: Mapping[str, Any]) -> bool:
    """Whether the job has the title that was typed. An associate director is no research associate."""
    return role <= _title_words(row) and not ("associate" in role and "director" not in role and re.search(r"\bassociate (?:director|dir|vice|medical|vp|principal)\b", row["title"], re.I)
                                              and not re.search(r"\bresearch associate\b", row["title"], re.I))


def title_said(text: str) -> set[str]:
    """The words of the job title in a sentence, as they were typed: {"lab", "tech"}."""
    said = _TITLE.search(text) if text else None
    return {w for w in re.findall(r"[^\W_]+", said[0].lower())} if said else set()


def _role(text: str) -> set[str]:
    """The words of a job title that was typed: {"clinical", "research", "coordinator"}."""
    said = _TITLE.search(text) if text else None
    words = {{"tech": "technician", "laboratory": "lab"}.get(w, w) for w in re.findall(r"[^\W_]+", said[0].lower().removesuffix("s"))} if said else set()
    if "manager" in words and "lab" in words:   # who runs the lab
        return {"lab", "manager"}
    if "scientist" in words:   # "research scientist" is how people say scientist
        words -= {"research"}
    return words - _RANKS   # "lab technician" is any technician in a lab; "clinical research coordinator" is one occupation


_BENCH_TITLES = {"technician", "assistant", "associate", "operator", "analyst", "histotechnician", "phlebotomist", "chemist", "microbiologist"}
_TRADES = {"technician", "nurse", "programmer"}   # one word that names the work itself: an engineer's post is not a technician's
_RANKS = {"lab", "laboratory", "senior", "junior", "principal", "staff"}


def _parts(cat: Catalog, ask: Ask, ix: Index) -> list[_Part]:
    always = lambda words: lambda i: words  # noqa: E731
    out: list[_Part] = []
    narrow: dict[str, list[str]] = {}
    for n in ask.named:
        narrow.setdefault(n.partition(":")[0], []).append(n)
    for k in ask.about:
        if k in BY_KEY:
            name = BY_KEY[k].label
            topic = _topic_ids(ix, k)
            if k in narrow:
                word = " or ".join(f"\u201c{next((p.rstrip('*') for p in BY_KEY[k].phrases if p.rstrip('*').lower() == n.partition(':')[2]), n.partition(':')[2])}\u201d" for n in narrow[k])
                said = frozenset().union(*(mentions(cat, n) for n in narrow[k]))
                out.append(_Part(said, 2.0, always(f"does not mention {word}"), True))
                out.append(_Part(topic, 2.0, lambda i, word=word, said=said: f"names {word} only in passing" if i in said else "", True))
            else:
                out.append(_Part(topic, 3.0, always(f"not listed under {name}" if BY_KEY[k].kind == "discipline" else f"does not name {in_sentence(k)}"), True))
    for w in dict.fromkeys(_pieces(ask.words)):
        found = _word_scores(cat, w)
        if found:
            out.append(_Part(frozenset(found), 1.5, always(f"does not mention \u201c{as_typed(w)}\u201d"), True))
    for facet, chosen in ask.filters.items():
        if facet not in ("career", "state", "work") or not chosen:
            continue
        hold = frozenset().union(*(ix.having.get((facet, v), frozenset()) for v in chosen))
        stated = ix.stated.get(facet, frozenset())
        if facet == "career":
            who = " or ".join(_LEVEL_FOR[c] for c in chosen if c in _LEVEL_FOR)
            out.append(_Part(hold, 2.0, lambda i, who=who, stated=stated: f"is not for {who}" if i in stated else f"does not say it is for {who}"))
        elif facet == "work":
            how = " or ".join(_PLACED[c] for c in chosen if c in _PLACED)
            out.append(_Part(hold, 1.5, lambda i, how=how, stated=stated: f"is not {how}" if i in stated else f"does not say it is {how}"))
        else:
            where = " or ".join(FACET_BY_KEY["state"].values[c] for c in chosen)
            out.append(_Part(hold, 2.0, always(f"not in {where}")))
    if ask.place:
        out.append(_Part(in_place(ix, ask.place), 2.4, always(f"not in {ask.place}")))
    role = set() if set(ask.filters.get("type") or ()) & FUNDING_TYPES else _role(ask.text)
    if len(role) > 1 or role & _TRADES:
        out.append(_Part({i for i, r in ix.rows.items() if is_called(role, r)}, 2.0, always("a different job title")))
    if ask.visa:
        out.append(_Part({i for i, r in ix.rows.items() if visa_rule(r) == "sponsors"}, 2.0, always("does not say it can sponsor a visa")))
    if ask.no_degree:
        out.append(_Part({i for i, r in ix.rows.items() if needs_no_degree(r)}, 1.0, always("does not state a degree")))
    if ask.takes:
        name = {"associate": "an Associate degree", "bachelors": "a Bachelor's degree", "masters": "a Master's degree"}[ask.takes]
        out.append(_Part({i for i, r in ix.rows.items() if (d := (r["facts"].get("degree") or {}).get("least")) and d not in ("none", "md") and DEGREE_RANK.get(d, 9) <= DEGREE_RANK[ask.takes]}, 1.5,
                         lambda i: f"asks for more than {name}" if ix.rows[i]["facts"].get("degree") else "does not state a degree"))
    if ask.month:
        out.append(_Part({i for i, r in ix.rows.items() if (r["deadline"] or "").startswith(ask.month)}, 1.5, lambda i: "closes at another time" if ix.rows[i]["deadline"] else "does not state a closing date"))
    if ask.pay:
        out.append(_Part({i for i, r in ix.rows.items() if (yearly(r) or 0) >= ask.pay}, 1.5, lambda i: "pays less" if yearly(ix.rows[i]) else "does not state its pay in US dollars"))
    if ask.sector:
        out.append(_Part({i for i, r in ix.rows.items() if in_biotech(r)}, 1.5, always("not at a biotech or pharma company")))
    if ask.paid:
        out.append(_Part({i for i, r in ix.rows.items() if r["pay_max"] or r["award_max"]}, 0.7, always("does not state pay")))
    return out


def _near(cat: Catalog, ask: Ask, ix: Index, status: Mapping[str, str], today: str, shown: Collection[str], typed: Mapping[str, float], room: int) -> list[tuple[str, list[str], bool]]:
    """(id, what it misses, whether it takes any health field) for postings that have most of what was asked, best first. The kind of
    opportunity, who may apply and what the person ruled out still hold: a grant is never close to a job (science audit 2)."""
    parts, role, here = _parts(cat, ask, ix), _role(ask.text), in_place(ix, ask.place) if ask.place else set()
    whole = sum(p.weight for p in parts)
    subject = any(p.subject for p in parts)
    if len(parts) < 2 and not subject or room < 1:
        return []
    types, who = set(ask.filters.get("type") or ()), set(ask.filters.get("applicant") or ())
    applies = frozenset().union(*(ix.having.get(("applicant", v), frozenset()) for v in who)) if who else ix.everything
    unsaid = ix.everything - ix.stated.get("applicant", frozenset())
    away = frozenset().union(*(ix.having.get(("state", s), frozenset()) for s in ask.not_state)) if ask.not_state else frozenset()
    levels = set(ask.filters.get("career") or ())
    health = bool(areas([k for k in ask.about if k in BY_KEY and BY_KEY[k].kind == "discipline"]) & {"life", "social"}) and bool(types & FUNDING_TYPES)
    got: list[tuple[float, str, list[str], bool]] = []
    others: list[tuple[float, str, list[str], bool]] = []   # right in level, place or kind, and of another subject: only when nothing else is near
    for i, row in ix.rows.items():
        if status[i] == "closed" or i in shown or types and row["type"] not in types or i not in applies and i not in unsaid or i in away or ask.org and row["org"] != ask.org or ask.no_phd and asks_for_a_phd(row):
            continue
        if ask.visa and visa_rule(row) == "refuses" or ask.no_degree and (row["facts"].get("degree") or {}).get("least") not in (None, "school") or ask.doctor and not for_doctor(row, ask.doctor):
            continue
        if ask.filters.get("status") and status[i] not in ask.filters["status"]:
            continue
        has = [i in p.ids for p in parts]
        any_field = health and bool(row["facts"].get("any_field")) and not any(h and p.subject for h, p in zip(has, parts))
        off = not any_field and subject and not any(h and p.subject for h, p in zip(has, parts))   # of another subject
        if not any_field and not any(has):
            continue
        said = {t["value"] for t in row["tags"] if t["facet"] == "career"}
        if levels & _NOT_A_FULL_JOB and (said and not said & levels or levels <= _NOT_A_FULL_JOB and not said and row["type"] in ("research_position", "postdoc")):
            continue   # it is for somebody else: a job that is for students or postdocs says so
        share = sum(p.weight * (1.0 if h else 0.45 if any_field and p.subject else 0.0) for h, p in zip(has, parts)) / whole
        there = bool(ask.place) and i in here   # in the very town that was typed: near, whatever else differs
        if share < (0.45 if any_field else 0.3 if off or there else 0.5):
            continue
        bench = bool(role & _TRADES or "associate" in role or "assistant" in role) and bool(_BENCH_TITLES & _title_words(row))   # a lab assistant is nearer a lab technician than a director is
        misses = [w for h, p in zip(has, parts) if not h and not (any_field and p.subject) and (w := p.misses(i))]
        (others if off and not there else got).append((3.0 * share + 2.4 * there * (share >= 0.5) + 0.6 * there + 0.8 * bench + 2.0 * typed.get(i, 0.0) - _FEW.get((row["facts"].get("award") or {}).get("needs", ""), 0.0) - 1.5 * not_for_all(row, today) - 0.5 * (status[i] == "unconfirmed"), i, misses, any_field))
    got = got or (others if not shown else [])
    got.sort(key=lambda x: (-x[0], x[1]))
    return [(i, misses, any_field) for _, i, misses, any_field in got[:room]]


def _back(day: str) -> int:
    return -int(day.replace("-", "")) if day else 0


MOST_PAIRS = 12


def wider(cat: Catalog, ask: Ask, today: str) -> list[Wider]:
    """What a wider search would give, most useful first. Only offers that really find something, and never one applied quietly.
    First every single change; when none helps, two changes at once (the first few pairs); and last the subject alone."""
    ones: list[tuple[str, Any]] = []
    if ask.words and not ask.about and re.search(r"scholarship|fellowship", ask.text, re.I):   # "fulbright scholarship": the nearest thing here, not everything
        ones.append(("Fellowships here", lambda a: replace(a, words="", filters={"type": ("fellowship",)})))
        return [w for w in [Wider(ones[0][0], ones[0][1](ask), count(cat, ones[0][1](ask), today))] if w.count]
    if len(ask.about) > 1 and not ask.any_topic:
        ones.append(("Match at least one topic instead of all of them", lambda a: replace(a, any_topic=True)))
    if ask.named:
        ones.append((f"Drop {' and '.join(f'\u201c{n.partition(':')[2]}\u201d' for n in ask.named)}", lambda a: replace(a, named=())))
    if ask.words:
        ones.append((f"Drop \u201c{ask.words}\u201d", lambda a: replace(a, words="")))
    if ask.place:
        ones.append((f"Look beyond {ask.place}", lambda a: replace(a, place="")))
    if ask.org:
        ones.append((f"Look beyond {ask.org}", lambda a: replace(a, org="")))
    if ask.paid:
        ones.append(("Include postings that do not state pay", lambda a: replace(a, paid=False)))
    if ask.within:
        ones.append(("Any closing date", lambda a: replace(a, within=0)))
    if ask.visa:
        ones.append(("Include postings that say nothing of visas", lambda a: replace(a, visa=False)))
    if ask.no_phd:
        ones.append(("Include postings that ask for a PhD", lambda a: replace(a, no_phd=False)))
    for f, chosen in ask.filters.items():
        if chosen and f in FACET_BY_KEY:
            ones.append((f"Any {FACET_BY_KEY[f].label.lower()}", lambda a, f=f: replace(a, filters={k: v for k, v in a.filters.items() if k != f})))

    if ask.about and (ask.filters or ask.words or ask.place):
        ones.append(("Any subject", lambda a: replace(a, about=(), any_topic=False)))

    def tried(options: Iterable[tuple[str, Ask]]) -> list[Wider]:
        found = [Wider(words, other, count(cat, other, today)) for words, other in options]
        return sorted((w for w in found if w.count), key=lambda w: -w.count)
    out = tried((words, change(ask)) for words, change in ones)[:5]
    if not out:
        pairs = [(a, b) for i, a in enumerate(ones) for b in ones[i + 1:]][:MOST_PAIRS]
        out = tried((f"{a[0]}, and {b[0][0].lower()}{b[0][1:]}", b[1](a[1](ask))) for a, b in pairs)[:4]
    if ask.about and len(ones) > 1:
        out += tried([(f"Only {' and '.join(BY_KEY[k].label for k in ask.about if k in BY_KEY)}", Ask(about=ask.about, any_topic=ask.any_topic))])
    return out


_known: dict[tuple, tuple[str, ...]] = {}


def _slip(typed: str, word: str) -> bool:
    """Whether one is the other with a slip of the fingers: two letters swapped, or one letter wrong, missing or doubled inside a long
    word. A name that only ends differently ("Moderna", "electrician") is another word, and stays as typed."""
    if typed.startswith(word) or word.startswith(typed):
        return False
    if sorted(typed) == sorted(word):
        return True
    if len(typed) < 7 or abs(len(typed) - len(word)) > 1:
        return False
    a, b = (typed, word) if len(typed) <= len(word) else (word, typed)
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    return any(b[:n] + b[n + 1:] == a for n in range(len(b)))


def spelled(cat: Catalog, text: str) -> tuple[str, list[tuple[str, str]]]:
    """The sentence with words no posting has put right, when one word used here is almost the same: "protien", "san fransisco".
    What was changed is told, so it is never silent (re-test 3)."""
    ix = index(cat)
    kept = (str(cat.path), cat.version())
    if kept not in _known:
        _known.clear()
        said = Counter(w for r in ix.rows.values() for w in re.findall(r"[a-z]{4,}", f"{r['title']} {r['place']} {r['org']}".lower()))
        said.update(w for t in TERMS for p in t.phrases for w in re.findall(r"[a-z]{4,}", p.lower()))
        _known[kept] = tuple(w for w, n in said.most_common())
    out, changed = text, []
    for word in dict.fromkeys(re.findall(r"[A-Za-z]{5,}", text)):
        low = word.lower()
        if low in _known[kept] or low.endswith("s") and low[:-1] in _known[kept] or _word_scores(cat, low):
            continue
        near = [w for w in difflib.get_close_matches(low, _known[kept], 4, 0.84) if w[0] == low[0] and _slip(low, w)]
        if near:
            changed.append((word, near[0]))
            out = re.sub(rf"\b{re.escape(word)}\b", near[0], out)
    return out, changed


def plain_words(cat: Catalog, words: str) -> set[str]:
    """Words more than a quarter of everything here uses ("have", "team", "strong"): they tell nothing apart."""
    some = 0.25 * len(index(cat).rows)
    whole = {w for p in _pieces(words) if " " in p for w in p.split()}
    return {w for w in dict.fromkeys(words.split()) if w not in whole and len(_word_scores(cat, w) or ()) > some and not any(rule.search(w) for rule in STUDY_NAMES)}   # "biology" is a subject, however many say it


def unknown_words(cat: Catalog, words: str) -> list[str]:
    """Words typed that no posting in the catalogue has."""
    return [w for p in dict.fromkeys(_pieces(words)) if not _word_scores(cat, p) for w in p.split()]


def near_topics(ask: Ask) -> list[str]:
    """Neighbouring fields to offer, never to add by themselves."""
    chosen = [*ask.about, *(ask.filters.get("discipline") or ())]
    return [k for k in dict.fromkeys(n for c in chosen if c in BY_KEY for n in BY_KEY[c].near) if k not in chosen][:4]
