"""Why an opportunity may or may not fit a person, in reasons they can check (2026-12-23).

There is no percentage. The one number is a count of skills the posting names that the person's résumé shows. Relevance and
eligibility are separate: a close match can still ask for a degree the person does not have, and that is said first. A
preferred skill that is missing is never a barrier; a fact neither side states is *unknown*, not a no."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Any

from gambit.opportunities import tagging
from gambit.opportunities.awards import NEEDS
from gambit.opportunities.degrees import RANK, Held, areas, best_fit, reads_as_phd, works_in
from gambit.opportunities.profile import ADDED, Profile
from gambit.opportunities.taxonomy import BY_KEY, CAREERS, DEGREE_RANK, DEGREES, SUBJECTS

LABELS = {"strong": "Strong alignment", "transferable": "Relevant transferable skills", "stretch": "Possible stretch", "little": "Little overlap found",
          "conflict": "Asks for something you may not have", "institution": "An organization applies", "unknown": "Not enough information"}


@dataclass(frozen=True)
class Skill:
    key: str
    label: str
    strength: str
    quote: str        # the posting's words
    yours: str = ""   # the résumé's words


@dataclass(frozen=True)
class Check:
    kind: str    # applicant | degree | level | seniority | years | authorization
    state: str   # ok | gap | conflict | institution | sponsor | unknown
    words: str
    quote: str = ""
    short: str = ""   # the same in three or four words, for a row


@dataclass(frozen=True)
class Fit:
    label: str
    words: str
    have: tuple[Skill, ...]              # named or required, and on the résumé
    missing: tuple[Skill, ...]           # named or required, not on the résumé
    extra: tuple[Skill, ...]             # only preferred, and on the résumé
    missing_preferred: tuple[Skill, ...]
    shared: tuple[str, ...]              # field labels on both sides
    toward: tuple[str, ...]              # goal fields this one is in
    checks: tuple[Check, ...]
    now: float                           # ordering only, never shown
    next: float

    @property
    def named(self) -> int:
        """Skills the posting names or asks for. Preferred ones are counted apart: lacking one is never a mark against anybody."""
        return len(self.have) + len(self.missing)


_DOCTORS = {"physician": "MD or DO", "pharmacist": "PharmD", "veterinarian": "DVM", "dentist": "DDS or DMD", "other": "professional doctorate"}


def _equivalent(quote: str) -> str:
    """" or equivalent experience" only when the posting says experience."""
    return " or equivalent experience" if re.search(r"experience|years|substitut", quote, re.I) and not re.search(r"\bequivalent (?:education|degree)\b", quote, re.I) else " or equivalent education" if re.search(r"\bequivalent education\b", quote, re.I) else " or equivalent"


def degree_word(degree: Mapping[str, Any]) -> str:
    """The least degree asked for, by the name the posting itself uses."""
    if degree["least"] == "md":
        named = [_DOCTORS[k] for k in degree.get("of") or ()]
        return " or ".join(named) if named else "MD or other medical degree"
    if degree["least"] == "phd":
        also = [_DOCTORS[k] for k in degree.get("of") or ()] if degree.get("md") else []
        return " or ".join(["PhD" if re.search(r"Ph\.?\s?D", degree["quote"], re.I) else "doctorate", *also])
    if degree["least"] == "school":
        return "high school diploma or equivalent"
    return f"{DEGREES[degree['least']]} degree"


def _have(degree: str) -> str:
    return {"none": "no finished degree yet", "phd": "a PhD", "md": "a professional doctorate", "associate": "an Associate degree", "school": "a high school diploma"}.get(degree) or f"a {DEGREES[degree]} degree"


UNSAID_DEGREE = "Names no degree"
OTHER_SUBJECT = "Wants "   # how the short form of "your degree is in another subject" starts
_GRADUATE_TITLE = re.compile(r"\b(scientist|engineer|\w*biologist|\w*chemist|statistician|physicist|director|investigator|manager|leader)\b", re.I)
_JUNIOR_TITLE = re.compile(r"\b(associate(?! (?:\w+ )?(?:director|professor|principal|medical))|assistant(?! (?:director|professor))|coordinator|technician|specialist|analyst)\b", re.I)
_ORGANIZATIONS = {"university": "universities", "nonprofit": "nonprofits", "small_business": "small companies", "company": "companies", "government": "governments"}


def _organizations(applicants: Mapping[str, str]) -> str:
    kinds = [w for k, w in _ORGANIZATIONS.items() if k in applicants]
    which = f": {', '.join(kinds[:-1])} and {kinds[-1]}" if len(kinds) > 1 else f": {kinds[0]}" if kinds else ", and the notice says which"
    return f"Organizations apply{which}. A person goes through one, starting with its research office."


def _wants(fields: list[str]) -> str:
    return OTHER_SUBJECT + SUBJECTS[fields[0]].label + (" or similar" if len(fields) > 1 else "")


_STUDENTS = {"bachelors": "undergraduate", "masters": "Master's", "phd": "PhD"}


def _cut(quote: str, most: int = 280) -> str:
    """Cut at a word, and said."""
    return quote if len(quote) <= most else quote[:quote.rfind(" ", 0, most)] + " \u2026"


def _students(levels: Collection[str]) -> str:
    kinds = [w for k, w in _STUDENTS.items() if k in levels]
    return kinds[0] if len(kinds) == 1 else f"{', '.join(kinds[:-1])} or {kinds[-1]}"


def _some(fields: list[str]) -> str:
    """"Chemistry, Physics and 2 more"."""
    labels = list(dict.fromkeys(SUBJECTS[f].label for f in fields))
    return ", ".join(labels) if len(labels) < 4 else f"{', '.join(labels[:3])} and {len(labels) - 3} more"


def years_for(o: Mapping[str, Any], me: Profile) -> tuple[int, str, str]:
    """(years asked for, " with a PhD", what else to know) for the person's own degree. When the posting gives no number for it, the one
    for the nearest lower degree is told, and that it is another degree's."""
    each = o["facts"].get("years_by_degree") or {}
    if not each or not me.degree:
        return o["facts"]["years"]["least"], "", ""
    if me.degree in each and not (me.degree == "md" and _doctor(me, (o["facts"].get("degree") or {}).get("of") or ()) is False):   # a PharmD's number is not a dentist's
        return each[me.degree], f" with {_have(me.degree)}", ""
    rank = lambda k: DEGREE_RANK.get(k, 0)  # noqa: E731
    below = [k for k in each if rank(k) < rank(me.degree)]
    if not below and not any(o["facts"]["years"]["least"] == n for n in each.values()):   # "8 years (or 6 with a PhD)": the first number is everybody else's
        return o["facts"]["years"]["least"], "", ""
    near = max(below, key=rank) if below else min(each, key=rank)
    return each[near], f" with {_have(near)}", f" It gives none for {_have(me.degree)}." if below else ""


# What a rule means for the person. Their nationality or visa is never asked for, so it is said and never judged.
_LIMIT_WORDS = {"nationality": ("Only people of some countries can apply. Read which.", "Nationality rule"), "clearance": ("Asks for a US security clearance, or for a US person as export law defines it.", "Security clearance rule"),
                "citizen": ("Has a citizenship rule. Read it before you apply.", "Citizenship rule"), "sponsorship": ("The employer does not sponsor a visa, or asks for permission to work without a limit.", ""),
                "sponsors": ("It says it can sponsor a visa.", ""), "permission": ("Asks for permission to work in the country.", "")}


def _held(me: Profile) -> tuple[Held, ...]:
    """The person's degrees, also for someone who only told us a level."""
    if me.held:
        return me.held
    return (Held(me.degree, me.subject, True, me.subject_fields),) if me.degree not in ("", "none") else ()


def _yours(me: Profile, about: Held | None) -> str:
    """"a Bachelor's degree in Biology": the finished degree, with only its own subject."""
    held = _held(me)
    top = about if about and about.done else next((h for h in held if h.done and h.degree == me.degree), None)
    if about and not about.done and about.subject:
        rest = f"{_have(me.degree)}{f' in {top.subject}' if top and top.subject else ''}"
        return f"{rest}, and are studying {about.subject}"
    if top is None:
        return _have(me.degree)
    return f"{_have(top.degree)}{f' in {top.subject}' if top.subject else ''}"


def _doctor(me: Profile, asked: Collection[str]) -> bool | None:
    """Whether the person's professional doctorate is one of those the posting names; None when either side does not say which."""
    kinds = {h.kind for h in _held(me) if h.degree == "md" and h.kind}
    return bool(kinds & set(asked)) if kinds and asked else None


def _yours_doctor(me: Profile) -> str:
    kind = next((h.kind for h in _held(me) if h.degree == "md" and h.kind), "")
    return f"a {_DOCTORS[kind].split(' or ')[0]}" if kind and kind != "physician" else "an MD" if kind else "a professional doctorate"


def _shut_out(o: Mapping[str, Any], me: Profile) -> Check | None:
    """The posting refuses people with this person's degree, or doctoral students."""
    rule = o["facts"].get("shut_out")
    if not rule:
        return None
    if me.student == "graduate" and "phd_student" in rule["who"] and reads_as_phd(me.level_quote, _held(me)):
        return Check("shut_out", "conflict", "It says PhD students are not eligible.", rule["quote"], "Not for PhD students")
    if me.degree in rule["who"]:
        return Check("shut_out", "conflict", f"It says it is not meant for people with {_have(me.degree)}." if tagging._NOT_MEANT.search(rule["quote"]) else f"It says people with {_have(me.degree)} are not eligible.", rule["quote"], f"Not for {'PhD' if me.degree == 'phd' else DEGREES[me.degree]} holders")
    return None


def _best_of(o: Mapping[str, Any], me: Profile) -> Profile:
    """The person with the doctorate this posting asks for, when they hold two: an MD-PhD is an MD for a physician's job and a PhD for a
    scientist's (final check, F2)."""
    done = {h.degree for h in _held(me) if h.done}
    if not {"phd", "md"} <= done or me.degree not in ("phd", "md"):
        return me
    needs = (o["facts"].get("award") or {}).get("needs")
    least = (o["facts"].get("degree") or {}).get("least")
    return replace(me, degree="md" if least == "md" or needs == "clinical" else "phd")


def _checks(o: Mapping[str, Any], me: Profile) -> list[Check]:
    me = _best_of(o, me)
    studies = [t["value"] for t in o["tags"] if t["facet"] == "studies" and t["value"] in SUBJECTS]
    asked_in = " ".join(dict.fromkeys(t["quote"] for t in o["tags"] if t["facet"] == "studies"))
    facts, out = o["facts"], []
    applicants = {t["value"]: t["quote"] for t in o["tags"] if t["facet"] == "applicant"}
    funding = o["source"] == "grants_gov"
    award = facts.get("award") or {}
    if funding:
        quote = "; ".join(dict.fromkeys(applicants.values()))
        if award:   # what the program itself is, before what kinds of organization the listing names
            state = {"person": "ok", "sponsor": "sponsor", "university": "institution", "company": "institution"}[award["submits"]]
            out.append(Check("applicant", state, award["words"], applicants.get("individual", "") if state == "ok" and applicants.get("individual") != award["words"] else "", award["short"]))
        elif facts.get("through_institution") and o["type"] == "fellowship":
            out.append(Check("applicant", "sponsor", "You are the fellow. Your university or another sponsor submits the application with you.", _cut(quote), "With a sponsor"))
        elif facts.get("through_institution"):
            out.append(Check("applicant", "institution", _organizations(applicants), _cut(quote), "Organizations only"))
        elif "individual" in applicants:
            out.append(Check("applicant", "ok", "A person can apply. The notice names individuals as applicants.", applicants["individual"], "Open to individuals"))
        else:
            out.append(Check("applicant", "unknown", "The listing does not settle whether a person can apply. Read who may submit in the full notice.",
                             facts.get("eligibility_quote") or _cut(quote), "Check who can apply"))
    careers = {t["value"]: t["quote"] for t in o["tags"] if t["facet"] == "career"}
    students = {k: q for k, q in careers.items() if k in ("undergraduate", "graduate")}
    degree = facts.get("degree")
    refused = _shut_out(o, me)
    if refused:
        out.append(refused)
    needs = award.get("needs")
    if needs and (me.student or me.degree):
        words, short, enough, perhaps = NEEDS[needs]
        near = me.student == "graduate"   # on the way to a doctorate
        if needs == "dual":
            state = "unknown" if near else "conflict"
        elif not perhaps and not enough:   # asks for something we do not know of the person
            state = "gap" if near or me.degree in ("phd", "md") else "conflict"
        else:
            state = "ok" if me.degree in enough else "unknown" if me.degree in perhaps else "gap" if near or me.degree in ("phd", "md") else "conflict"
        out.append(Check("level", state, words, o["title"], "" if state == "ok" or state == "unknown" and needs != "dual" else short))
    elif "postdoctoral" in careers and not students and (me.student or me.degree):
        done, near = me.degree in ("phd", "md"), me.student == "graduate"
        out.append(Check("level", "ok" if done else "gap" if near else "conflict", "For people with a PhD." if done else "For people with a PhD, or about to finish one.", careers["postdoctoral"], "" if done else "For people with a PhD"))
    elif students:
        kinds = [k for k in CAREERS if k in students]
        names, one = " and ".join(kinds), " or ".join(kinds)
        quote = next(iter(students.values()))
        kinds_taken = (facts.get("studying") or {}).get("levels") or []
        mine_now = "bachelors" if me.student == "undergraduate" else "" if me.student != "graduate" or me.level_quote == ADDED and not any(h.subject for h in _held(me) if not h.done) else "phd" if reads_as_phd(me.level_quote, _held(me)) else "masters"
        if kinds_taken:   # an internship for PhD students is not one for "graduate students" (science audit 3, R3)
            names = one = _students(kinds_taken)
        if refused:
            pass   # "Takes graduate students" would be true of others and wrong for this one
        elif kinds_taken and me.student and not mine_now:
            out.append(Check("level", "unknown", f"For a current {one} student. Check that this is you.", quote, f"For {one} students"))
        elif kinds_taken and me.student == "graduate" and any(h.kind and h.kind in ((degree or {}).get("of") or ()) for h in _held(me) if not h.done):   # "pursuing a PharmD or PhD"
            out.append(Check("level", "ok", f"For people studying for {_yours_doctor(replace(me, held=tuple(h for h in _held(me) if not h.done)))}, among others.", (degree or {}).get("quote") or quote, "Takes your degree"))
        elif kinds_taken and me.student and mine_now not in kinds_taken:
            out.append(Check("level", "conflict", f"For a current {one} student.", quote, f"For {one} students"))
        elif me.student in students:
            out.append(Check("level", "ok", f"Open to {names} students.", quote, f"Takes {me.student}s" if me.student == "undergraduate" else f"Takes {_students([mine_now])} students" if mine_now and kinds_taken else "Takes graduate students"))
            now = [h for h in _held(me) if not h.done] or list(_held(me))
            fit, about = best_fit(now, studies, asked_in, 0)
            if studies and fit == "far":
                out.append(Check("degree", "gap", f"It names {_some(studies)}. Yours is in {about.subject}.", (degree or {}).get("quote") or quote, _wants(studies)))
        elif me.student or me.degree:
            out.append(Check("level", "conflict", f"For a current {one} student.", quote, f"For {one} students"))
        else:
            out.append(Check("level", "unknown", f"For a current {one} student. Add your level to compare.", quote))
    elif degree and degree["least"] == "none" and me.student and not refused:
        out.append(Check("level", "ok", "For people who are studying now.", degree["quote"], "Takes students"))
    elif o["type"] == "internship" and me.degree and not me.student and not refused:
        out.append(Check("level", "gap", "An internship. Most are for current students.", o["title"], "An internship"))
    elif me.student and o["type"] == "research_position" and not degree and "entry" not in careers:
        out.append(Check("level", "unknown", "Does not say whether a student can apply. It reads as a full job.", "", ""))
    elif degree and degree["least"] != "none":
        least = f"Asks for {'an' if degree_word(degree)[:2] in ('MD', 'As') else 'a'} {degree_word(degree)}" + ("" if degree["firm"] or degree["least"] == "school" else _equivalent(degree["quote"]))
        if not me.degree:
            out.append(Check("degree", "unknown", f"{least}. Add your degree to compare.", degree["quote"]))
        elif refused:
            pass
        elif degree["least"] == "phd" and me.degree == "md" and (not degree.get("md") or _doctor(me, degree.get("of") or ()) is False):
            out.append(Check("degree", "unknown", f"{least}. You have {_yours_doctor(me)}. Check that they accept it.", degree["quote"]))
        elif degree["least"] == "md" and me.degree == "md" and _doctor(me, degree.get("of") or ()) is False:   # a pharmacist cannot take a physician's post
            out.append(Check("degree", "conflict", f"{least}. You have {_yours_doctor(me)}.", degree["quote"], least))
        elif DEGREE_RANK[me.degree] >= DEGREE_RANK[degree["least"]] and (degree["least"] != "md" or me.degree == "md"):
            fit, about = best_fit(_held(me), studies, asked_in, RANK.get(degree["least"], 0)) if studies and degree["least"] not in ("md", "school") else ("match", None)
            theirs = f"Yours is in {about.subject}" if about and about.subject else ""
            out.append(Check("degree", "ok", f"{least}." if degree["least"] == "school" else f"{least}. You have {_yours(me, about)}.", degree["quote"]) if fit == "match" else
                       Check("degree", "gap", f"{least} and names {_some(studies)}. {theirs}.", degree["quote"], _wants(studies)) if fit == "far" else
                       Check("degree", "unknown", f"{least} and names {_some(studies)}. " + (f"{theirs}, which is close. Check that they accept it." if fit == "near" and theirs else "Check that your subject fits."), degree["quote"]))
        else:
            have = _have(me.degree)
            out.append(Check("degree", "conflict" if degree["firm"] else "gap", f"{least}. You have {have}.", degree["quote"], least))
    elif not funding and me.degree in ("none", "associate") and not me.student and "entry" not in careers and _GRADUATE_TITLE.search(o["title"]):
        out.append(Check("degree", "unknown", "We found no degree requirement in the posting. Jobs with this kind of title usually ask for a Bachelor's degree or more, so check first.", "", UNSAID_DEGREE))
    elif not funding:
        out.append(Check("degree", "unknown", "We found no degree requirement in the posting."))
    senior = next((k for k in ("lead", "experienced") if k in careers), "")
    if senior and me.student:
        role = "a lead role" if senior == "lead" else "mid to senior level" if careers[senior].startswith("Level set") else "a senior role"   # the employer's own form says only "mid-senior"
        out.append(Check("seniority", "conflict" if senior == "lead" else "gap", f"{role[0].upper()}{role[1:]}, and you are studying now.", "" if careers[senior].startswith("Level set") else careers[senior], role))
    if facts.get("years") and not ((facts.get("most_by_degree") or {}).get(me.degree) and not (facts.get("years_by_degree") or {}).get(me.degree)):
        n, mine, more = years_for(o, me)
        asks = f"Asks for {n} or more years of experience{mine}.{more}" if n else f"Asks for no years of experience{mine}."
        line = " \u00b7 ".join(facts.get("year_lines") or ()) or facts["years"]["quote"]
        if me.years is None or me.student or not n:
            out.append(Check("years", "unknown" if n else "ok", f"{asks} Compare with your own." if n else asks, line))
        else:   # enough years is never a tick: only the person knows whether they were of the kind it means (science audit 2, N15)
            enough = me.years >= n
            out.append(Check("years", "unknown" if enough else "gap", f"{asks} Your résumé says {me.years}." + (" Check that they are of the same kind." if enough else ""), line, "" if enough else f"Asks for {n} years"))
    most = (facts.get("most_by_degree") or {}).get(me.degree) or (facts.get("at_most") or {}).get("n")
    if most:   # a post for people near the start: too much experience shuts a person out as surely as too little
        over = me.years is not None and not me.student and me.years > most
        out.append(Check("most", "conflict" if over else "unknown", f"Takes at most {most} years of experience since your degree." + (f" Your résumé says {me.years}." if over else ""), (facts.get("at_most") or {}).get("quote") or " \u00b7 ".join(facts.get("year_lines") or ()), f"At most {most} years" if over else ""))
    if award.get("citizen"):
        out.append(Check("authorization", "unknown", award["citizen"]))
    out += [Check("authorization", "unknown", _LIMIT_WORDS[x["kind"]][0], x["quote"], _LIMIT_WORDS[x["kind"]][1]) for x in facts.get("limits") or []]
    return out


def _level_points(o: Mapping[str, Any], me: Profile, checks: list[Check]) -> float:
    """How far the posting's level is from the person's, for ordering only. Level comes before skills: a perfect skill list on a
    role that asks for a PhD is not a student's best match."""
    points = 2.0 if me.student and o["type"] == "internship" else -3.0 if me.student and o["type"] == "research_position" else 0.0   # a full job is not for now
    lead = any(t["facet"] == "career" and t["value"] == "lead" for t in o["tags"])
    if lead and not me.student and (me.years is None or me.years < 5):
        points -= 2.5   # nothing says this person has led anything: a director's job is not where to start
    award = o["facts"].get("award") or {}
    for c in checks:
        if c.kind == "shut_out" or c.kind == "most" and c.state == "conflict":
            points -= 12.0
        elif c.kind == "level":
            points += {"ok": 1.5, "gap": -3.0, "conflict": -6.0, "unknown": -1.0}.get(c.state, 0.0)
        elif c.kind == "degree" and c.short.startswith(OTHER_SUBJECT):
            points -= 3.0
        elif c.kind == "degree" and c.short == UNSAID_DEGREE:
            points -= 2.5
        elif c.kind == "degree" and c.state in ("gap", "conflict"):
            apart = DEGREE_RANK[o["facts"]["degree"]["least"]] - DEGREE_RANK.get(me.degree, 0)
            points -= (2.0 if c.state == "conflict" else 1.2) * max(1, apart)
        elif c.kind == "degree" and c.state == "ok":
            least = o["facts"]["degree"]["least"]
            above = DEGREE_RANK.get(me.degree, 0) - DEGREE_RANK[least]
            # what asks for this very degree fits best; what asks for two levels less is work the person has left behind
            points += 2.5 if least == me.degree == "md" else 1.5 if above == 0 else 1.0 if above == 1 else -1.0 * (above - 1)
        elif c.kind == "seniority":
            points -= 2.0
        elif c.kind == "years":
            n = years_for(o, me)[0]
            points -= min(3.5, 0.8 * n) if me.student else min(3.0, 0.5 * max(0, n - me.years)) if me.years is not None else min(3.0, 0.35 * n)
        elif c.kind == "applicant":
            # an award a person wins, alone or with a sponsor, is worth more than one skill in common; one only an organization can win is not for them
            points += -0.5 if award.get("link") else {"institution": -7.0, "ok": 2.0 if award else 0.0, "sponsor": 1.2 if award else -0.5, "unknown": -4.0}.get(c.state, 0.0)
    if me.degree in ("phd", "md") and not me.student and o["type"] == "research_position" and (o["facts"].get("degree") or {}).get("least") not in ("phd", "md", "masters") and _JUNIOR_TITLE.search(o["title"]):
        points -= 2.5   # a post one starts in with less, not where a doctorate is used
    if me.years is not None and me.years >= 8 and award.get("careers") == ["postdoctoral"]:
        points -= 2.5   # for the first years after a doctorate
    closed = (o["facts"].get("closed_to") or {}).get("kind")
    return points - (6.0 if closed in ("one", "holders") else 0.0)


_NEARBY = 0.45      # a field next to the person's own
_OLDER = 0.7        # one their résumé names, but not what they studied last


def _own_fields(me: Profile) -> dict[str, float]:
    """The person's fields and how much each is theirs: what they studied last, then the others their résumé names, then the fields next
    to the first."""
    held = _held(me)
    last = [h.fields for h in held[:1] if h.fields] + [h.fields for h in held if h.fields and not h.done]   # a doctor of medicine names no subject: what the résumé says then counts whole
    first = {f for fields in last for f in works_in(fields) if f in BY_KEY}
    out = {n: _NEARBY for f in first or me.fields if f in BY_KEY for n in BY_KEY[f].near}
    out |= {f: _OLDER if first else 1.0 for f in me.fields}
    return out | {f: 1.0 for f in first}


_SAID = {"title": 3.0, "required": 2.2, "stated": 2.2, "preferred": 1.4, "mentioned": 1.0}


def _field_points(fields: Mapping[str, str], wanted: Mapping[str, float], any_field: bool, health: bool) -> float:
    """How near the posting's own fields are to these. A posting that says it is about something else is far, whatever tools it shares."""
    if any_field:   # NIH's own notices take any health field
        return 1.3 if health else -2.0
    if not fields:
        return -0.5
    if not wanted:
        return 0.0
    main = max(_SAID.get(s, 1.0) for s in fields.values())
    best = max(wanted.get(f, 0.0) * _SAID.get(s, 1.0) for f, s in fields.items())
    outside = main >= 2.2 and not any(wanted.get(f) for f, s in fields.items() if _SAID.get(s, 1.0) == main)
    return best - (2.0 if outside or not best else 0.0)


_LEADS = re.compile(r"\b(?:director|head|vice president|vp|leader|manager|staff|principal|chief)\b", re.I)
_DOCTORS_START = re.compile(r"\bmedical director\b", re.I)   # a usual first post in industry for a practising physician


def compare(o: Mapping[str, Any], me: Profile) -> Fit:
    have, missing, extra, softer = [], [], [], []
    for t in o["tags"]:
        if t["facet"] != "skill" or t["value"] not in BY_KEY:
            continue
        skill = Skill(t["value"], BY_KEY[t["value"]].label, t["strength"], t["quote"], me.skills.get(t["value"], ""))
        soft = t["strength"] == "preferred"
        (extra if skill.yours and soft else have if skill.yours else softer if soft else missing).append(skill)
    fields = {t["value"]: t["strength"] for t in o["tags"] if t["facet"] == "discipline" and t["value"] in BY_KEY}
    shared, toward = [f for f in fields if f in me.fields], [f for f in fields if f in me.goals]
    checks = _checks(o, me)
    states = {c.state for c in checks}
    must = len(have) + len(missing)
    share = len(have) / must if must else 0.0
    steady = len(have) / (must + 2)   # for ordering: one skill out of one says less than four out of five
    level_known = not (me.student and any(c.kind == "level" and c.state == "unknown" for c in checks))
    if me.empty:
        label = "unknown"
    elif "institution" in states:
        label = "institution"
    elif any(c.kind == "applicant" and c.state == "unknown" for c in checks):
        label = "unknown"
    elif "conflict" in states:
        label = "conflict"
    elif not have and not shared and not toward:
        label = "little" if must or fields else "unknown"
    elif "gap" in states:
        label = "stretch"
    elif shared and len(have) >= 2 and share >= 0.6 and level_known:
        label = "strong"
    elif len(have) >= 2 and share >= 0.4:
        label = "transferable"
    else:
        label = "stretch"
    words = ("Add your skills to compare." if me.empty else "" if not must else
             ("You have the one skill we found in it." if have else "We did not see the one skill we found in it.") if must == 1 else f"You have {len(have)} of the {must} skills we found in it.")
    weight = {"title": 2.0, "required": 1.5, "mentioned": 1.0, "preferred": 0.6}
    skills = min(3.5, 0.8 * sum(weight.get(s.strength, 1.0) for s in (*have, *extra)))
    level = _level_points(o, _best_of(o, me), checks)
    studies_named = any(t["facet"] == "studies" for t in o["tags"])
    any_field, health = bool(o["facts"].get("any_field")), ("life", "social")
    mine = _own_fields(me)
    now = skills + 2.5 * steady - 0.2 * min(4, len(missing)) + level + _field_points(fields, mine, any_field, bool(areas(list(mine)) & set(health)))
    # a new direction: a goal field first, and the more the posting is about it the better; then the person's level, then skills that
    # carry over. A missing skill costs nothing, because that is the point of a stretch
    aimed = {f: s for f, s in fields.items() if s != "mentioned" or f not in me.goals}   # one passing word does not make a job "toward your goal"
    aim = _field_points(aimed, {g: 1.0 for g in me.goals}, any_field, bool(areas(list(me.goals)) & set(health)))
    ahead = 1.4 * aim + 0.4 * _field_points(fields, mine, any_field, True) + 1.2 * skills + level - (6.0 if not toward and not any_field else 0.0) - (4.0 if not have and not extra and not any_field and not any(c.kind == "degree" and c.state == "ok" and studies_named for c in checks) else 0.0)
    if must and not have and not any_field:   # it promises "use skills you already have": sharing none of those named breaks that
        ahead -= 4.0
    if toward and not any(f in me.fields for f in toward) and _LEADS.search(o["title"]) and not _DOCTORS_START.search(o["title"]):   # nobody starts in a new field by directing it
        ahead -= 4.0
    ahead += 0.8 * max(0, sum(1 for f in toward if fields[f] in ("title", "required")) - 1)
    names = lambda keys: tuple(BY_KEY[k].label for k in keys)  # noqa: E731
    return Fit(label, words, tuple(have), tuple(missing), tuple(extra), tuple(softer), names(shared), names(toward), tuple(checks), now, ahead)


_SETTINGS = frozenset({"epidemiology", "clinical_research"})   # ways of working, not a medical specialty
_GERMAN = re.compile(r"\([mwfdx](?:\s?/\s?[mwfdx]){1,2}\)", re.I)
_TRIAL = re.compile(r"clinical trial required", re.I)


def is_step(o: Mapping[str, Any], me: Profile, fit: Fit, *, abroad: bool = False) -> bool:
    """Whether a posting is a sound next step toward the person's goals. Everything has to hold, and what is not known counts as no:
    "Toward my goals" promises a goal field and something the person already brings, so a short list is right and a full one of weak
    ones is not (2026-12-23). ``abroad`` when the person asked for a place themselves."""
    facts, careers = o["facts"], {t["value"] for t in o["tags"] if t["facet"] == "career"}
    states = {(c.kind, c.state) for c in fit.checks}
    if not me.goals or facts.get("closed_to") or any(s in ("conflict", "gap", "institution") for _, s in states) or ("applicant", "unknown") in states:
        return False
    fields = {t["value"]: t["strength"] for t in o["tags"] if t["facet"] == "discipline" and t["value"] in BY_KEY}
    if o["source"] == "grants_gov":   # an award for this person's level, in the goal field or in any health field
        trial = _TRIAL.search(o["title"]) and "clinical_research" not in (*me.goals, *me.fields)
        near = any(fields.get(g) in ("title", "required", "stated") for g in me.goals) or facts.get("any_field") and bool(areas(list(me.goals)) & {"life", "social"})
        award = facts.get("award") or {}
        early = me.degree == "md" and award.get("needs") != "clinical" or award.get("key") == "DP5"   # the first years after a PhD, and a doctor has awards of their own
        return bool(near) and ("level", "ok") in states and not trial and not early
    main = max((_SAID.get(s, 1.0) for s in fields.values()), default=0.0)
    known = {*me.goals, *me.fields}
    if not any(_SAID.get(fields.get(g, ""), 0.0) >= 2.2 for g in me.goals) or not any(_SAID.get(s, 1.0) == main for f, s in fields.items() if f in known):
        return False   # the goal is what the job is about, not a word in passing, and the job is not mainly about a third thing
    if _GERMAN.search(o["title"]) or not abroad and set(o.get("states") or ()) == {"intl"}:
        return False
    least, rank = (facts.get("degree") or {}).get("least"), DEGREE_RANK.get(me.degree, 0)
    if least == "md" and not (set(fit_fields(o)) & set(me.fields)) - _SETTINGS:   # a neurologist does not run an eye care program
        return False
    if (_LEADS.search(o["title"]) or "lead" in careers) and not (least == "md" and me.degree == "md") and not any(g in me.fields for g in me.goals if g in fields):
        return False   # nobody starts in a new field by leading it
    if me.degree in ("phd", "md") and (_JUNIOR_TITLE.search(o["title"]) or least in ("school", "associate")) or least and least != "none" and rank - DEGREE_RANK.get(least, 0) >= 2 and me.degree not in (facts.get("years_by_degree") or {}):
        return False   # work the person has left behind
    if any(c.short == UNSAID_DEGREE for c in fit.checks) or facts.get("years") and me.years is None and years_for(o, me)[0] >= 5:
        return False
    if facts.get("years") and years_for(o, me)[0] >= 4 and not fit.shared:
        return False   # nobody has four years in a field they are moving into
    starting = "entry" in careers or least == "school"
    if me.student and o["type"] == "research_position" and not (starting and least in ("school", "associate", None)):
        return False   # a full job is not for now
    if any(c.kind == "level" and c.state == "unknown" for c in fit.checks) and not starting:
        return False
    if fit.named:
        return len(fit.have) * 3 >= fit.named and (len(fit.have) > 1 or fit.named < 3)   # Python alone does not make a chemist
    subject = any(t["facet"] == "studies" for t in o["tags"]) and ("degree", "ok") in states
    return subject or starting or least == "md"   # a doctor brings the degree and, above, the specialty


def fit_fields(o: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(t["value"] for t in o["tags"] if t["facet"] == "discipline" and t["value"] in BY_KEY)

def line(fit: Fit) -> tuple[str, str]:
    """(tone, a few words) for one row: what stands in the way first, then what lines up. Reasons and a count, never a grade, so a
    row cannot say one thing and its numbers another (UX audit 1, finding 5)."""
    if fit.label == "unknown" and not any(c.short for c in fit.checks):
        return "plain", ""
    first = ("conflict", "gap", "institution", "sponsor", "unknown")
    stops = [c.short for c in sorted((c for c in fit.checks if c.short and c.state in first), key=lambda c: (c.kind != "shut_out", c.kind != "authorization" or c.state != "unknown", first.index(c.state)))]
    helps = [c.short for c in fit.checks if c.short and c.state == "ok" and c.kind in ("level", "applicant")]
    count = [f"{len(fit.have)} of {fit.named} skill{'' if fit.named == 1 else 's'}"] if fit.named else []
    field = [] if any(s.startswith(OTHER_SUBJECT) for s in stops) else ["toward your goal"] if fit.toward else ["your field"] if fit.shared else []
    words = [*stops, *helps, *count, *field]
    tone = "warn" if any(c.state == "conflict" for c in fit.checks) else "plain"   # one colour, for what stands in the way
    words = list(dict.fromkeys(words))
    text = ", ".join(w if n == 0 or w[:2].isupper() else w[:1].lower() + w[1:] for n, w in enumerate(words))   # one sentence, one capital
    return tone, text[:1].upper() + text[1:]
