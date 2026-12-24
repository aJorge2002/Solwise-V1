"""The words Discover shows, worked out from records (2026-12-23). Pure: no request, no database, no clock.

Plain words, one place for each: what it is, who runs it, where, when it closes, what it pays, and what is not stated."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from gambit.opportunities import awards, match, place as places, prepare, profile, query, search, sources
from gambit.opportunities.catalog import LEFT_OUT, OLD_DAYS
from gambit.opportunities.organizations import BIOTECH, KINDS, ORGANIZATIONS
from gambit.opportunities.place import Place
from gambit.opportunities.taxonomy import APPLICANTS, BY_KEY, CAREERS, DEGREE_RANK, FACET_BY_KEY, FACETS, KIND_WORDS, STATES, STATUS, SUBJECTS, TYPES, WORK, in_sentence

ROWS_OPEN = 6       # choices shown before "Show all"
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_SIGN = {"USD": "$", "GBP": "£", "EUR": "€"}


def day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{_MONTHS[d.month - 1]} {d.day}, {d.year}"


def _money(value: float, currency: str = "USD", short: bool = False) -> str:
    sign = _SIGN.get(currency, f"{currency} ")
    if short and value >= 1_000_000:
        return f"{sign}{value / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    return f"{sign}{value:,.0f}" if value == int(value) else f"{sign}{value:,.2f}"


LIMIT_HEADS = {"nationality": "Nationality", "citizen": "Citizenship", "clearance": "Security clearance", "sponsorship": "Permission to work", "sponsors": "Visa", "permission": "Permission to work"}
_PRO = {"physician": "MD", "pharmacist": "PharmD", "veterinarian": "DVM", "dentist": "dental degree"}


def level_words(me: profile.Profile) -> str:
    """What was read of a person's level, for them to say yes or no to: "studying for a PhD in Neuroscience now, with a finished Bachelor's
    degree in Psychology"."""
    def name(h: Any) -> str:
        word = _PRO.get(h.kind, "professional doctorate") if h.degree == "md" else DEGREE_NAMES[h.degree]
        return word + (f" in {h.subject}" if h.subject else "")
    now = [name(h) for h in me.held if not h.done][:2]
    done = [name(h) for h in me.held if h.done]
    done = done[:2] if {"md", "phd"} <= {h.degree for h in me.held if h.done} else done[:1]
    parts = []
    if now:
        parts.append(f"studying for {'an' if now[0].startswith(('MD', 'Associate')) else 'a'} {' and a '.join(now)} now")
    if done:
        parts.append(f"{'with ' if now else ''}a finished {' and a finished '.join(done)}")
    if now and not done and me.degree == "none":
        parts.append("with no finished college degree yet")
    elif now and not done and me.degree:   # nobody starts a doctorate with nothing: said, so it can be put right
        parts.append(f"so with a finished {DEGREE_NAMES[me.degree]} before it")
    return ", ".join(parts) or ("no finished college degree" if me.degree == "none" else "")


DEGREE_NAMES = {"school": "high school diploma", "associate": "Associate degree", "bachelors": "Bachelor's degree", "masters": "Master's degree", "phd": "PhD", "md": "MD"}


def _in_its_words(quote: str) -> str:
    """The posting's own line, or nothing when the employer set the fact in a form field and there is no line to show."""
    return "" if "set by the employer" in quote.lower() else quote


def pay(o: Mapping[str, Any]) -> str:
    if o["pay_max"] or o["pay_min"]:
        low, high = (_money(o[k], o["pay_currency"]) if o[k] else "" for k in ("pay_min", "pay_max"))
        amount = f"from {low}" if not high else f"up to {high}" if not low else low if low == high else f"{low} to {high}"
        return f"{amount[0].upper()}{amount[1:]} {'an' if o['pay_period'] == 'hour' else 'a'} {o['pay_period']}" + (", differs by place" if o["facts"].get("pay_varies") else ", by level or place" if o["facts"].get("pay_spans") else "")
    if o["award_max"] and 1_000 <= o["award_max"] <= 200_000_000:   # "$6" and "$1,000,000,000" are slips and placeholders in the listing
        return f"Awards up to {_money(o['award_max'], short=True)}"
    if o["award_min"] and not o["award_max"] and 1_000 <= o["award_min"] <= 200_000_000:
        return f"Awards from {_money(o['award_min'], short=True)}"
    return ""


def closes(o: Mapping[str, Any], today: str) -> tuple[str, bool]:
    """(words, soon). Soon is two weeks or less."""
    if not o["deadline"]:
        return "", False
    left = (date.fromisoformat(o["deadline"]) - date.fromisoformat(today)).days
    facts = o.get("facts") or {}
    step = facts.get("first_step")
    if left > 0 and step and step["day"] < today and step["must"]:
        return f"A required first step was due {day(step['day'])}", False
    if left > 0 and step and step["must"]:
        near = (date.fromisoformat(step["day"]) - date.fromisoformat(today)).days
        return f"First step due {day(step['day'])}" + (f", then closes {day(o['deadline'])}" if step["day"] < o["deadline"] else ""), near <= 14
    if left > 5 * 365:
        return "No fixed closing date", False   # "closes in 2076" is a form's way of saying never (UX audit 1, finding 18)
    if facts.get("many_dates") == "next" and left >= 0:
        return f"Next due date {day(o['deadline'])}" + (f", {'today' if left == 0 else 'tomorrow' if left == 1 else f'in {left} days'}" if left <= 30 else "") + ". NSF programs often repeat", left <= 14
    if facts.get("many_dates") == "several" and left > 0 and not awards.usual_left(o["title"], today, o["deadline"]):
        return f"Its usual due dates have passed. Notice ends {day(o['deadline'])}", left <= 30
    if facts.get("many_dates") and left > 0:
        return f"Notice ends {day(o['deadline'])}, " + ("several due dates a year" if facts["many_dates"] == "several" else "with earlier due dates possible"), False
    if left < 0:
        return f"Closed {day(o['deadline'])}", False
    near = "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
    return f"Closes {day(o['deadline'])}" + (f", {near}" if left <= 30 else ""), left <= 14


_CODE = {name: code for code, name in STATES.items()}


def _short(place: str) -> str:
    """"Boston, MA": a US state by its letters, and no country after it."""
    parts = [p.strip() for p in place.split(",")]
    parts = [_CODE.get(p, p) if n else p for n, p in enumerate(re.sub(r"^([A-Z]{2}) USA?$", r"\1", p) for p in parts)]
    if len(parts) > 2 and parts[-1] in ("United States", "United States of America", "USA", "US") and parts[-2] in STATES:
        parts.pop()
    return ", ".join(parts)


def where(o: Mapping[str, Any], limit: int = 2) -> str:
    named = [_short(p.strip()) for p in o["place"].split(";") if p.strip()]
    return "; ".join(named[:limit]) + (f" and {len(named) - limit} more" if len(named) > limit else "")


def _work(o: Mapping[str, Any], place: str) -> str:
    several = o["facts"].get("works") or []
    if len(several) > 1:
        return " or ".join([WORK[several[0]], *(WORK[w].lower() for w in several[1:])])
    one = o["work"] or (several[0] if several else "")
    return "" if one == "remote" and "remote" in place.lower() else WORK.get(one, "")


def forecast_words(o: Mapping[str, Any], today: str) -> str:
    """A planned notice has two planned days, the one it opens and the one applications are due: each is said as what it is."""
    opens, due = o["facts"].get("opens") or "", o["facts"].get("due") or ""
    if due and due < today:
        return f"Announced, but its planned closing day, {day(due)}, has passed without it opening"
    if opens and opens < today:
        return f"Announced, not open yet. It was planned to open about {day(opens)}, which has passed" + (f". Applications were planned to be due about {day(due)}" if due else "")
    plan = " and ".join(w for w in (f"to open about {day(opens)}" if opens else "", f"to close about {day(due)}" if due else "") if w)
    return "Announced, not open yet" + (f". Planned {plan}. {'Both days' if opens and due else 'The day'} can change" if plan else "")


def quoted_or(words: Collection[str]) -> str:
    return " or ".join(f"\u201c{w}\u201d" for w in words)


def forecast_short(o: Mapping[str, Any], today: str) -> str:
    """The same for one row, in one line."""
    opens, due = o["facts"].get("opens") or "", o["facts"].get("due") or ""
    if due and due < today:
        return "Announced, but its planned closing day has passed"
    if opens:
        return f"Not open yet. Its planned day, about {day(opens)}, has passed" if opens < today else f"Not open yet, planned for about {day(opens)}"
    return "Not open yet"


def told(got: Any, a: search.Ask, total: int, dropped: list[str], unstated: int = 0) -> list[str]:
    """What was done with the sentence, short: what was let go, what was relaxed, what was not used."""
    out = [*got.notes]
    if a.sector:
        out.append(f"Biotech and pharma means {len(BIOTECH)} companies here, such as AbbVie, Natera and Recursion. Testing labs such as Eurofins are not among them.")
    if got.own and not set(got.own) & set(a.about):
        out.append(f"Nothing there names {' or '.join(BY_KEY[k].label for k in got.own)}, so these are the other jobs there.")
    plain = [w for w in got.words.split() if w not in a.words.split() and w not in dropped] if got.words else []
    if plain and a.text:
        out.append(f"Most postings say {quoted_or(plain)}, so {'it was' if len(plain) == 1 else 'they were'} not used.")
    if a.words and dropped and set(dropped) >= set(a.words.split()) and not a.about:   # the one word that mattered is in no posting
        return [*out, f"No posting here mentions {quoted_or(dropped)}."]
    if not total:
        if dropped:
            out.append(f"No posting here mentions {quoted_or(dropped)}, so {'it was' if len(dropped) == 1 else 'they were'} left out.")
        return out
    quoted = quoted_or
    gone = [n for n in got.named if n not in a.named and n.partition(":")[0] in a.about]
    if gone:
        out.append(f"None of these mentions {quoted(n.partition(':')[2] for n in gone)}. They are about {' and '.join(BY_KEY[n.partition(':')[0]].label for n in gone)}.")
    if a.first == "sbir":
        out.append("SBIR and STTR notices come first. NIH's own take any health topic.")
    if a.unstated and unstated == total:
        missing = [w for k, w in (("career", {"postdoctoral": "is for postdocs", "undergraduate": "is for undergraduates", "graduate": "is for graduate students", "faculty": "is for new faculty", "entry": "is for people starting out"}),
                                  ("work", {"remote": "is remote", "hybrid": "is hybrid", "onsite": "is on site"}), ("applicant", {"individual": "takes a person", "small_business": "takes small companies", "university": "takes universities"}), ("state", STATES)) for w in [w.get(v) for v in a.filters.get(k, ())] if w]
        out.append(f"Nothing here says it {' or '.join(missing[:2]) if missing and missing[0] not in STATES.values() else 'is in ' + ' or '.join(missing[:2]) if missing else 'fits'}. These do not say, so check first.")
    if a.any_topic and not got.any_topic:
        out.append("Nothing covers all of these subjects. These cover at least one.")
    if a.any_word:
        out.append(f"Nothing has all of \u201c{a.words}\u201d. These have at least one of the words, closest first.")
    if dropped:
        out.append(f"No posting here mentions {quoted(dropped)}, so {'it was' if len(dropped) == 1 else 'they were'} left out.")
    return out


def closed_words(o: Mapping[str, Any], today: str) -> str:
    """Why one is closed: only what we know. A job we left out is still listed there, and one unseen for two months may be."""
    if o["source_status"] == LEFT_OUT:
        return "The posting changed and no longer reads as a science role, so we stopped following it."
    if o["gone_at"]:
        return "The source no longer lists it."
    return "Its closing date has passed." if o["deadline"] and o["deadline"] < today else f"We have not seen it at its source since {day(o['last_seen'])}."


def when(days: int) -> str:
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"


def age(posted: str, today: str) -> str:
    """Said only when a posting is old enough to wonder about: four months or more."""
    if not posted or (date.fromisoformat(today) - date.fromisoformat(posted)).days < 120:
        return ""
    d = date.fromisoformat(posted)
    return f"Posted {_MONTHS[d.month - 1]} {d.year}"


_WHO_ICON = {"institution": "i-building", "sponsor": "i-building", "ok": "i-ok", "unknown": "i-question"}


def who(o: Mapping[str, Any]) -> dict[str, str] | None:
    """Who may apply for funding, said to everyone, résumé or not. Jobs are always for a person."""
    if o["source"] != "grants_gov":
        return None
    c = next(c for c in match.compare(o, profile.Profile()).checks if c.kind == "applicant")
    closed = o["facts"].get("closed_to")
    if closed and closed["kind"] != "some":
        words, short = _CLOSED_TO[closed["kind"]]
        return {"words": words, "short": short, "quote": closed["quote"], "tone": "warn", "icon": "i-alert", "link": ""}
    return {"link": (o["facts"].get("award") or {}).get("link", ""), "words": c.words, "short": c.short, "quote": c.quote, "tone": {"institution": "warn", "unknown": "warn", "ok": "good"}.get(c.state, "plain"), "icon": _WHO_ICON[c.state]}


_CLOSED_TO = {"one": ("Written for one named applicant. Others are not considered.", "One applicant only"), "holders": ("Only for those who already hold an earlier award, or are already partners.", "Only for those already in it")}
LIMITED = "A limited competition: only some organizations can apply. The notice says which."


def fit_line(fit: match.Fit | None) -> dict[str, str] | None:
    """The reason under a result. Who may apply is already on the row, so it is not said twice."""
    if fit is None:
        return None
    tone, words = match.line(replace(fit, checks=tuple(c for c in fit.checks if c.kind != "applicant")))
    return {"tone": tone, "label": words, "detail": ""} if words else None


def _asks(o: Mapping[str, Any]) -> str:
    """What a posting asks for first, for a row without a match: skills, else its fields."""
    asked = [in_sentence(t["value"]) for t in o["tags"] if t["facet"] == "skill" and t["strength"] in ("title", "required")][:3]
    if asked:
        return f"Asks for {', '.join(asked[:-1])} and {asked[-1]}" if len(asked) > 1 else f"Asks for {asked[0]}"
    return ", ".join(BY_KEY[t["value"]].label for t in o["tags"] if t["facet"] == "discipline")[:90]


_SILENT = {"career": "a career level", "applicant": "who can apply", "state": "a place", "place": "a place", "work": "whether it is remote", "paid": "pay", "within": "a closing date", "visa": "whether it sponsors a visa", "pay": "its pay in US dollars", "takes": "a degree", "month": "a closing date", "no_degree": "a degree", "no_phd": "whether it needs a PhD"}


def silent_words(keys: Collection[str]) -> str:
    """What one posting leaves unsaid of what was asked, and nothing that it does say."""
    words = list(dict.fromkeys(_SILENT[k] for k in keys if k in _SILENT))
    return f"Does not state {', '.join(words[:-1])} or {words[-1]}" if len(words) > 1 else f"Does not state {words[0]}" if words else ""


_STUDENT = {"bachelors": "undergraduate", "masters": "Master's", "phd": "PhD"}


def studying_words(facts: Mapping[str, Any]) -> str:
    """"A current Master's or PhD student": who an internship takes, never a degree they have not finished."""
    kinds = [_STUDENT[k] for k in (facts.get("studying") or {}).get("levels") or ()]
    if not kinds:
        return "A current student"
    words = kinds[0] if len(kinds) == 1 else f"{', '.join(kinds[:-1])} or {kinds[-1]}"
    return f"A current {words} student"


def as_named(key: str, typed: str) -> str:
    """The narrow words as they are written: "HPLC", "cryo-EM"."""
    return next((p.rstrip("*") for p in BY_KEY[key].phrases if p.rstrip("*").lower() == typed.lower()), typed)


def misses_words(misses: Collection[str]) -> str:
    """What a near one lacks, as one sentence: "Not in Boston, does not mention protein"."""
    text = ", ".join(misses)
    return text[:1].upper() + text[1:]


def row(o: dict[str, Any], today: str, saved: Collection[str], pick: str, unstated: str = "", new: bool = False) -> dict[str, Any]:
    words, soon = closes(o, today)
    place = where(o)
    old = not o["deadline"] and o["posted"] and (date.fromisoformat(today) - date.fromisoformat(o["posted"])).days > OLD_DAYS and o["last_seen"] >= (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    status = {"unconfirmed": f"Posted {day(o['posted'])} with no closing date. Check that it is still open." if old else f"Last seen {day(o['last_seen'])}. Check that it is still open.", "forecast": forecast_short(o, today) if o["status"] == "forecast" else "", "closed": "Closed"}.get(o["status"], "")
    return {"id": o["id"], "title": o["title"], "org": o["org"] + (f" ({part})" if (part := o["facts"].get("institute")) else ""), "where": place, "type": TYPES[o["type"]], "work": _work(o, place), "closes": "" if o["status"] == "closed" and not o["deadline"] else words, "soon": soon,
            "pay": pay(o), "summary": o["summary"], "status": o["status"], "status_line": status, "saved": o["id"] in saved, "picked": o["id"] == pick, "who": who(o), "age": "" if "Posted" in status else age(o["posted"], today),
            "fit": fit_line(o.get("fit")), "unstated": unstated or silent_words(o.get("silent") or ()), "asks": _asks(o), "visa": "No visa sponsorship" if o["source"] != "grants_gov" and any(x["kind"] == "sponsorship" for x in o["facts"].get("limits") or []) else "Can sponsor a visa" if search.visa_rule(o) == "sponsors" else "", "misses": misses_words(o.get("misses") or ()), "is_new": new, "language": "Not written in English" if o["facts"].get("not_english") else "", "takes_any": "Takes any health field, so it names none" if o.get("takes_any") else ""}


_ICON = {"ok": "i-ok", "gap": "i-alert", "conflict": "i-alert", "unknown": "i-question"}


def _source(o: Mapping[str, Any]) -> dict[str, str]:
    known = sources.BY_KEY[o["source"]]
    return {"name": known.name, "host": (urlsplit(o["url"]).hostname or "").removeprefix("www."), "url": o["url"]}


def detail(o: dict[str, Any], today: str, fit: match.Fit | None, saved: Collection[str], related: list[dict[str, Any]], same_org: list[dict[str, Any]], same_org_n: int,
           changes: list[dict[str, str]], me: profile.Profile | None = None, name: str = "", kept: Mapping[str, Any] | None = None) -> dict[str, Any]:
    funding = o["source"] == "grants_gov"
    out = row(o, today, saved, o["id"])
    facts = o["facts"]
    tag = lambda facet: [t for t in o["tags"] if t["facet"] == facet]  # noqa: E731
    fit_lines: list[dict[str, str]] = []
    if fit is not None:
        order = ("conflict", "gap", "ok", "unknown")
        checks = sorted((c for c in fit.checks if c.kind != "applicant"), key=lambda c: order.index(c.state))
        said = [{"icon": _ICON[c.state], "tone": {"conflict": "warn", "gap": "warn", "ok": "good"}.get(c.state, "plain"), "words": c.words, "quote": _in_its_words(c.quote) if c.state in ("conflict", "gap") or c.kind in ("authorization", "years") else ""} for c in checks]
        fit_lines += [x for x, c in zip(said, checks) if c.state != "unknown"]
        for icon, tone, head, skills in (("i-ok", "good", "You have", fit.have), ("i-dot", "warn", "We did not see", fit.missing), ("i-ok", "good", "Would like, and you have", fit.extra),
                                         ("i-dot", "plain", "Would like, we did not see", fit.missing_preferred)):
            if skills:
                fit_lines.append({"icon": icon, "tone": tone, "head": head, "words": ", ".join(x.label for x in skills), "add": [{"key": x.key, "label": x.label} for x in skills] if "did not see" in head else []})
        for head, fields in (("Toward your goal", fit.toward), ("Your field", [f for f in fit.shared if f not in fit.toward])):
            if fields:
                fit_lines.append({"icon": "i-ok", "tone": "good", "head": head, "words": ", ".join(fields)})
        fit_lines += [x for x, c in zip(said, checks) if c.state == "unknown"]
    applicants = [APPLICANTS[t["value"]] for t in tag("applicant")]
    facts_known = [("Fields", ", ".join(BY_KEY[t["value"]].label for t in tag("discipline")[:5])), ("Career level", ", ".join(CAREERS[t["value"]] for t in tag("career"))),
                   ("Pay" if not funding else "Award to the applicant organization" if facts.get("through_institution") else "Award", "" if facts.get("pay_lines") or _in_its_words(facts.get("pay_quote") or "") else pay(o)), ("Pay, in its words", " · ".join(facts.get("pay_lines") or []) or _in_its_words(facts.get("pay_quote") or "")),
                   ("On site or remote, in its words", "" if (facts.get("work_quote") or "").startswith("#") else _in_its_words(facts.get("work_quote") or "")), ("Commitment", facts.get("commitment") or ""), ("Team", facts.get("team") or ""),
                   ("Kind of award", facts.get("instrument") or ""), ("Notice number", facts.get("number") or ""), ("Closing, in its words", facts.get("deadline_quote") or ""), ("Its dates, in its words", facts.get("dates_said") or ""),
                   ("An earlier step, in its words", (facts.get("first_step") or {}).get("quote", "")), ("Who can compete", LIMITED if (facts.get("closed_to") or {}).get("kind") == "some" else ""),
                   ("NIH's usual due dates", f"{facts['usual_dates']}. The notice can set its own." if facts.get("many_dates") and facts.get("usual_dates") else "")]
    silent = [w for w, missing in (("pay", not funding and not (o["pay_max"] or o["pay_min"])), ("a closing date", not o["deadline"] and not facts.get("deadline_quote") and not facts.get("due")), ("where the work happens", not funding and not o["place"]),
                                   ("whether it is remote", not funding and not o["work"] and not facts.get("works") and not facts.get("work_quote")), ("a degree", not funding and not facts.get("degree") and not facts.get("degree_wish"))) if missing]
    needs = []
    if facts.get("shut_out"):
        needs.append({"head": "Who is not eligible", "words": "", "quote": facts["shut_out"]["quote"]})
    if facts.get("degree"):
        needs.append({"head": "Degree", "words": f"{studying_words(facts) if facts['degree']['least'] == 'none' else match.degree_word(facts['degree'])}{'' if facts['degree']['firm'] or facts['degree']['least'] == 'school' else match._equivalent(facts['degree']['quote'])}", "quote": facts["degree"]["quote"]})
    elif facts.get("degree_wish"):
        needs.append({"head": "Preferred degree", "words": DEGREE_NAMES[facts["degree_wish"]["least"]], "quote": facts["degree_wish"]["quote"]})
    studies = tag("studies")
    if studies:
        needs.append({"head": "Fields of study it names", "words": ", ".join(dict.fromkeys(SUBJECTS[t["value"]].label for t in studies)), "quote": ""})
    if facts.get("years"):
        each = facts.get("years_by_degree") or {}   # each degree has its own number: say them all, lowest degree first
        words = ", ".join(f"{f'{n} or more years' if n else 'none needed'} with {'an' if d in ('associate', 'md') else 'a'} {DEGREE_NAMES[d]}" for d, n in sorted(each.items(), key=lambda x: DEGREE_RANK[x[0]])) if len(each) > 1 else f"{facts['years']['least']} or more years"
        needs.append({"head": "Experience", "words": words, "quote": " \u00b7 ".join(facts.get("year_lines") or ()) if len(each) > 1 else facts["years"]["quote"]})
    if facts.get("at_most"):
        needs.append({"head": "At most", "words": f"{facts['at_most']['n']} years of experience", "quote": facts["at_most"]["quote"]})
    needs += [{"head": LIMIT_HEADS[x["kind"]], "words": "", "quote": x["quote"]} for x in facts.get("limits") or []]
    if funding:
        needs.append({"head": "Who can apply", "words": ", ".join(applicants) or "Not stated in the listing", "quote": facts.get("eligibility_quote") or ""})
    mine = {x.key for x in (*fit.have, *fit.extra)} if fit else set()
    skills = {name_: [{"label": BY_KEY[t["value"]].label, "quote": t["quote"], "mine": t["value"] in mine} for t in tag("skill") if t["strength"] in kinds]
              for name_, kinds in (("Asked for", ("title", "required")), ("Preferred", ("preferred",)), ("Also mentioned", ("mentioned", "stated")))}
    seen = {"open": f"Listed there on {day(o['last_seen'])}.", "unconfirmed": f"Last seen there on {day(o['last_seen'])}. Check that it is still open before you spend time on it.",
            "forecast": f"{forecast_words(o, today) if o['status'] == 'forecast' else ''}. Listed there on {day(o['last_seen'])}.", "closed": closed_words(o, today) if o["status"] == "closed" else ""}[o["status"]]
    stuck = fit is not None and any(c.state == "conflict" for c in fit.checks)
    return {**out, "where": where(o, 6), "fit_lines": fit_lines, "fit": None if fit is None else {
                "head": "Check this before you apply" if stuck else "What lines up" if fit.have or fit.shared or fit.toward else "What we can compare", "words": fit.words, "have": len(fit.have), "named": fit.named,
                "tone": match.line(fit)[0], "ring": round(100 * len(fit.have) / fit.named) if fit.named else 0},
            "known": [k for k in facts_known if k[1]], "silent": silent, "needs": needs, "skills": {k: v for k, v in skills.items() if v}, "source": _source(o), "seen": seen, "funding": funding, "deadline": o["deadline"],
            "also": [{**a, "pay": pay({"pay_min": p[0], "pay_max": p[1], "pay_currency": p[2], "pay_period": p[3], "facts": {}}) if (p := a.get("pay")) else ""} for a in facts.get("also") or []],
            "related": related, "same_org": same_org, "same_org_n": same_org_n, "org_query": places.to_query(Place(search.Ask(org=o["org"]))), "steps": prepare.checklist(o, me or profile.Profile()),
            "letter": prepare.note(o, me, name=name) if me is not None else "", "stage": (kept or {}).get("stage", "saved"), "note": (kept or {}).get("note", ""),
            "changes": [f"{'Closing date' if c['field'] == 'deadline' else 'Title' if c['field'] == 'title' else 'Status'} changed on {day(c['at'])}, from {c['old'] or 'none'} to {c['new'] or 'none'}."
                        for c in changes[-3:]]}


def chips(p: Place) -> list[dict[str, str]]:
    """Every active part of the search, each with the address that removes only it."""
    a, out = p.ask, []

    def add(words: str, part: str, value: str = "") -> None:
        out.append({"words": words, "href": places.to_query(places.without(p, part, value))})
    for k in a.about:   # one idea, one chip: "HPLC" and not also "HPLC and chromatography". The near list shows the wider field
        words = [w for x, w in (n.split(":", 1) for n in a.named) if x == k]
        add(" or ".join(f"\u201c{as_named(k, w)}\u201d" for w in words) if words else BY_KEY[k].label, "about", k)
    if a.words:
        add(f"\u201c{search.as_typed(a.words)}\u201d" + (", any of these words" if a.any_word else ""), "words")
    for f in FACETS:
        chosen = a.filters.get(f.key, ())
        # "jobs" is three types and "funding" five: said once, removed once
        whole = {frozenset(query._JOBS): "Jobs", frozenset(query.FUNDING_TYPES): "Funding"}.get(frozenset(chosen)) if f.key == "type" else None
        if whole:
            add(whole, f.key)
        else:
            for v in chosen:
                if v not in a.about:   # ticking the field a sentence already named is one thing, said once
                    add(f.values[v], f.key, v)
    for on, words, part in ((a.place, a.place, "place"), (a.org, a.org, "org"), (a.paid, "States pay or award", "paid"), (a.no_phd, "Does not ask for a PhD", "no_phd"), (a.visa, "Can sponsor a visa", "visa"), (a.no_degree, "No college degree", "no_degree"), (a.pay, f"Can pay ${a.pay:,} a year or more", "pay"), (a.sector, "Biotech and pharma companies", "sector"), (a.doctor, {"physician": "Takes an MD or DO", "pharmacist": "Takes a PharmD", "veterinarian": "Takes a DVM", "dentist": "Takes a DDS or DMD"}.get(a.doctor, ""), "doctor"),
                            (a.within, f"Closes in {a.within} days", "within"), (a.month, f"Closes in {date.fromisoformat(a.month + '-01'):%B %Y}" if a.month else "", "month"),
                            (a.takes, {"associate": "Takes an Associate degree", "bachelors": "Takes a Bachelor's degree", "masters": "Takes a Master's degree"}.get(a.takes, ""), "takes")):
        if on:
            add(words, part)
    for v in a.not_state:
        add(f"Not in {STATES[v]}", "not_state", v)
    for v in a.prefer:
        add(f"{WORK[v]} preferred", "prefer", v)
    return out


_PLURAL = {"challenge": "challenges or prizes"}


def organization(ix: search.Index, org: str, today: str, here: Place) -> dict[str, Any] | None:
    """One organization, from what this list holds of it: what is open, the fields it works in, what it asks for most. Each part leads
    to those openings. Kind and place come from ROR, the public registry, when it was matched by hand."""
    status = ix.status(today)
    rows = [r for i, r in ix.rows.items() if r["org"] == org and status[i] != "closed"]
    if not rows:
        return None
    counted = lambda facet, strengths=None: Counter(t["value"] for r in rows for t in r["tags"] if t["facet"] == facet and t["value"] in BY_KEY and (strengths is None or t["strength"] in strengths)).most_common(4)  # noqa: E731

    def links(facet: str, found: list[tuple[str, int]]) -> list[dict[str, Any]]:
        base = replace(here, q="", read=(), pick="", ask=search.Ask(org=org))
        return [{"label": BY_KEY[v].label, "n": n, "href": places.to_query(replace(base, ask=replace(base.ask, filters={facet: (v,)})))} for v, n in found]
    types = Counter(r["type"] for r in rows)
    kinds = ", ".join(f"{n} {TYPES[t].lower() if n == 1 else _PLURAL.get(t) or TYPES[t].lower() + 's'}" for t, n in sorted(types.items(), key=lambda x: (-x[1], list(TYPES).index(x[0]))))
    month = (date.fromisoformat(today) - timedelta(days=30)).isoformat()
    known = ORGANIZATIONS.get(org)
    return {"name": org, "open": f"{len(rows)} open now: {kinds}.", "new": sum(r["posted"] >= month for r in rows if r["posted"]), "fields": links("discipline", counted("discipline")),
            "asks": links("skill", counted("skill", ("title", "required", "preferred"))),
            "known": known and {"about": " \u00b7 ".join(p for p in (KINDS[known.kind], known.place, f"since {known.since}" if known.since else "") if p), "site": known.site, "host": (urlsplit(known.site).hostname or "").removeprefix("www."),
                                "ror": f"https://ror.org/{known.ror}"}}


def filters(found: search.Found, p: Place) -> list[dict[str, Any]]:
    out = []
    for f in FACETS:
        options = found.facets[f.key]
        if not options:
            continue   # a filter nothing answers to is not drawn
        first = [o for i, o in enumerate(options) if i < ROWS_OPEN or o.chosen]
        out.append({"key": f.key, "label": f.label, "open": f.open or any(o.chosen for o in options), "first": first, "rest": [o for o in options if o not in first]})
    return out


def unstated_words(p: Place) -> str:
    """What the postings counted apart do not state."""
    a = p.ask
    names = [{"career": "a career level", "applicant": "who can apply", "state": "a place", "work": "whether they are remote"}[k] for k in a.filters if k in ("career", "applicant", "state", "work")]
    names += [w for on, w in ((a.place, "a place"), (a.visa, "whether they sponsor a visa"), (a.paid, "pay"), (a.pay, "their pay in US dollars"), (a.takes or a.no_degree, "a degree"), (a.month, "a closing date"), (a.within, "a closing date")) if on]
    names = list(dict.fromkeys(names))
    return " or ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def in_order(skills: Collection[str]) -> list[tuple[str, str]]:
    """A person's skills as chips: languages and tools first, as they would say them."""
    kinds = list(KIND_WORDS)
    return [(k, BY_KEY[k].label) for k in sorted(skills, key=lambda k: kinds.index(BY_KEY[k].kind))]


def skill_groups(chosen: Mapping[str, str], removed: Collection[str]) -> list[dict[str, Any]]:
    out = [{"label": label, "items": [{"key": t.key, "label": t.label, "on": t.key in chosen and t.key not in removed, "quote": chosen.get(t.key, "")}
                                      for t in BY_KEY.values() if t.kind == kind]} for kind, label in KIND_WORDS.items()]
    out.append({"label": "Fields you know", "items": [{"key": t.key, "label": t.label, "on": t.key in chosen and t.key not in removed, "quote": chosen.get(t.key, "")}
                                                       for t in BY_KEY.values() if t.kind == "discipline"]})
    return out


def by_stage(rows: list[dict[str, Any]], stages: Mapping[str, str], of: Mapping[str, str]) -> list[dict[str, Any]]:
    """Saved ones by how far each has come, once any has moved; otherwise one plain list."""
    if all(v == "saved" for v in of.values()):
        return [{"label": "", "rows": rows}]
    return [{"label": label, "rows": found} for key, label in stages.items() if (found := [r for r in rows if of.get(r.get("id") or r.get("opportunity_id"), "saved") == key])]


def by_step(rows: list[dict[str, Any]], steps: Mapping[str, bool], n: int, total: int, goals: list[str]) -> list[dict[str, Any]]:
    """Sorted by goals: the sound next steps, and apart from them the rest, so a weak one never stands in for a good one."""
    toward = " or ".join(goals)
    good, rest = [r for r in rows if steps.get(r["id"])], [r for r in rows if not steps.get(r["id"])]
    none = f"Nothing here is a clear next step toward {toward} yet. These are the nearest, and each says what stands in the way."
    return ([{"label": f"Good next steps toward {toward}", "rows": good, "n": n, "note": "They are about your goal and nothing we read rules you out. In the US unless you search a place."}] if good else []) + (
        [{"label": "Further off", "rows": rest, "n": total - n, "note": "These ask for more, or are about something else." if good else none}] if rest else [])


def picked(p: Place, oid: str) -> str:
    return places.to_query(replace(p, pick=oid))
