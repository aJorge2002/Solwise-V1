"""Who federal research awards are really for, and who sends the application (2026-12-23, science audit 1).

A notice's list of "eligible applicants" names organizations, which says nothing to a person about fellowships, career awards or
training programs. NIH prints an activity code in the title and NSF has a few named programs; this one table says what each means
for a person. Meanings follow NIH's page for each activity code (grants.nih.gov/funding/activity-codes, read 2026-12-23), the notices'
own text and NSF's program pages. What is not here is left to the notice's own words: nothing is guessed."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

NIH_CITIZEN = "NIH fellowships need a US citizen, US national or permanent resident by the time of the award."
NIH_CAREER = "NIH career awards of this kind need a US citizen, US national or permanent resident by the time of the award."
NSF_CITIZEN = "NSF fellowships need a US citizen, US national or permanent resident."
REU_DIRECTORY = "https://www.nsf.gov/funding/initiatives/reu/search"


@dataclass(frozen=True)
class Award:
    key: str
    kind: str                       # fellowship | career | training | small_business
    submits: str                    # person | sponsor (with the person) | university | company
    whom: str                       # who it is for, in plain words
    careers: tuple[str, ...] = ()   # the levels it is for, as in taxonomy.CAREERS
    needs: str = ""                 # what a person must already be: a key of NEEDS, or ""
    citizen: str = ""               # the rule, when the program has one
    link: str = ""                  # where a person really applies, when it is not here

    @property
    def words(self) -> str:
        return {"person": f"You apply yourself. It is for {self.whom}.",
                "sponsor": f"It is for {self.whom}. Your university or another sponsor sends the application with you.",
                "university": f"A university applies for this, not a student. {self.whom}",
                "company": "A small company applies, not a person."}[self.submits]

    @property
    def short(self) -> str:
        return {"person": "You apply yourself", "sponsor": "With a sponsor", "university": "Universities only", "company": "Small companies only"}[self.submits]


_JOIN = "People join through a university that already has one."
_CODES: dict[str, Award] = {
    "F30": Award("F30", "fellowship", "sponsor", "students in a combined program such as MD/PhD", ("graduate",), "dual", NIH_CITIZEN),
    "F31": Award("F31", "fellowship", "sponsor", "PhD students doing their dissertation research", ("graduate",), "", NIH_CITIZEN),
    "F32": Award("F32", "fellowship", "sponsor", "people with a doctorate in postdoctoral training", ("postdoctoral",), "phd", NIH_CITIZEN),
    "F33": Award("F33", "fellowship", "sponsor", "established researchers, at least seven years after their doctorate", ("experienced",), "senior", NIH_CITIZEN),
    "F99": Award("F99", "fellowship", "sponsor", "PhD students finishing their dissertation who plan a postdoc", ("graduate",)),
    "K99": Award("K99", "career", "sponsor", "postdocs moving to a first independent position, with no more than four years as a postdoc", ("postdoctoral",), "phd"),
    "KT1": Award("KT1", "career", "sponsor", "postdocs moving to a first independent position", ("postdoctoral",), "phd"),
    "K32": Award("K32", "career", "sponsor", "people about to begin a postdoc, or in its first two years", ("postdoctoral",), "phd"),
    "K01": Award("K01", "career", "sponsor", "late postdocs and new faculty who have a doctorate and want mentored research time", ("postdoctoral", "faculty"), "phd", NIH_CAREER),
    "KR1": Award("KR1", "career", "sponsor", "late postdocs and new faculty who have a research doctorate and want mentored research time", ("postdoctoral", "faculty"), "research"),
    **{c: Award(c, "career", "sponsor", "clinicians starting in research, with a clinical doctorate such as an MD, DDS or PharmD", ("postdoctoral", "faculty"), "clinical", NIH_CAREER) for c in ("K08", "K23")},
    "KC1": Award("KC1", "career", "sponsor", "clinicians starting in research, with a clinical doctorate such as an MD, DDS or PharmD", ("postdoctoral", "faculty"), "clinical"),
    "K76": Award("K76", "career", "sponsor", "clinician scientists who already lead research of their own as faculty", ("faculty",), "clinical", NIH_CAREER),
    "K25": Award("K25", "career", "sponsor", "people with an advanced degree in a quantitative science or engineering who want to move into health research", ("postdoctoral", "faculty"), "quantitative", NIH_CAREER),
    "K22": Award("K22", "career", "sponsor", "postdocs moving to a first faculty position", ("postdoctoral",), "phd", NIH_CAREER),
    "K02": Award("K02", "career", "sponsor", "newly independent scientists who already have research funding", ("faculty",), "funded", NIH_CAREER),
    "K07": Award("K07", "career", "sponsor", "faculty who build a field of teaching or research at their institution", ("faculty", "experienced"), "phd", NIH_CAREER),
    "K18": Award("K18", "career", "sponsor", "established investigators at associate or full professor level", ("experienced",), "senior_faculty", NIH_CAREER),
    "K24": Award("K24", "career", "sponsor", "mid-career clinicians who do research with patients and mentor others", ("experienced",), "clinical", NIH_CAREER),
    "KS1": Award("KS1", "career", "sponsor", "established clinician investigators who mentor others", ("experienced",), "clinical"),
    **{c: Award(c, "career", "sponsor", "established investigators", ("experienced",), "senior_faculty", NIH_CAREER) for c in ("K05", "K26")},
    "K38": Award("K38", "career", "sponsor", "clinicians who finished NIH's research in residency program (StARR)", ("postdoctoral",), "alumni"),
    "K43": Award("K43", "career", "sponsor", "junior faculty and scientists who are citizens of a low or middle income country and work at an institution there", ("postdoctoral", "faculty"), "abroad"),
    **{c: Award(c, "training", "university", "The university then chooses the postdocs and new faculty it supports.") for c in ("K12", "KL2", "KD1", "KM1")},
    **{c: Award(c, "training", "university", _JOIN) for c in ("T32", "T34", "T35", "T15", "T37", "T90", "TL1", "TL4", "R25", "R90", "UE5", "D43")},
    **{c: Award(c, "small_business", "company", "") for c in ("R41", "R42", "R43", "R44", "SB1", "U43", "U44", "UB1", "UT1", "UT2")},
}
# What each of ``needs`` asks of a person: (in words, for a row when they do not have it, the degrees that meet it, those that may)
NEEDS: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...]]] = {
    "phd": ("For people with a doctorate.", "Needs a doctorate", ("phd", "md"), ()),
    "research": ("For people with a research doctorate, such as a PhD.", "Needs a research doctorate", ("phd",), ("md",)),
    "clinical": ("For people with a clinical doctorate, such as an MD, DDS or PharmD. A PhD counts only in a clinical field, such as clinical psychology or nursing. Check the notice.", "Needs a clinical doctorate", ("md",), ()),
    "quantitative": ("For people with an advanced degree in a quantitative science or engineering.", "Needs a quantitative degree", (), ("phd", "md", "masters")),
    "senior": ("For researchers at least seven years past their doctorate.", "For senior researchers", (), ("phd", "md")),
    "senior_faculty": ("For established investigators, at associate or full professor level.", "For established faculty", (), ("phd", "md")),
    "funded": ("For independent scientists who already have research funding of their own.", "For funded investigators", (), ("phd", "md")),
    "dual": ("Only for students in a combined program such as MD/PhD.", "For MD/PhD students", (), ()),
    "intramural": ("Only for fellows who already work inside NIH.", "Fellows inside NIH only", (), ()),
    "abroad": ("Only for people who work at an institution in a low or middle income country, and are citizens of one.", "Low and middle income countries only", (), ()),
    "profession": ("Only for one health profession: the title says which.", "One profession only", (), ()),
    "alumni": ("Only for clinicians who finished NIH's StARR program in residency.", "StARR graduates only", (), ()),
}
_CODE = re.compile(r"\b(" + "|".join(sorted(_CODES, key=len, reverse=True)) + r")\b")
_NSF_POSTDOC = Award("nsf-postdoc", "fellowship", "person", "people who have or are about to finish a doctorate", ("postdoctoral",), "phd", NSF_CITIZEN)
_NIH_FELLOWS = Award("K22-NIH", "career", "sponsor", "postdoctoral fellows who already work inside NIH and are moving to a faculty position", ("postdoctoral",), "intramural", NIH_CAREER)
_AUDIOLOGISTS = Award("F-audiology", "fellowship", "sponsor", "clinical audiologists who are working toward a PhD", ("graduate",), "profession", NIH_CITIZEN)
_NASA_GRADUATES = Award("nasa-graduate", "fellowship", "sponsor", "graduate students, or people about to begin graduate study, at a US university", ("graduate",), "", "NASA's graduate fellowships need a US citizen, US national or permanent resident.")
_LASKER = Award("lasker", "career", "sponsor", "clinical researchers early in an independent career, first inside NIH and then outside it", ("faculty",), "clinical")
_EARLY_INDEPENDENCE = Award("DP5", "career", "sponsor", "people who have just finished a doctorate or clinical training and want to skip the postdoc", ("postdoctoral",), "phd")
_CLINICIANS_IN_AGING = Award("gemsstar", "career", "sponsor", "doctors in a medical or surgical specialty who are starting in aging research", ("faculty",), "clinical")
_MIDCAREER = Award("nsf-mca", "career", "sponsor", "associate professors, at that rank for at least three years", ("experienced",), "senior_faculty")
_NSF_GRFP = Award("nsf-grfp", "fellowship", "person", "students starting graduate study", ("graduate",), "", NSF_CITIZEN)
_UNIVERSITY_FELLOWS = Award("university-fellows", "training", "university", "The university then chooses its fellows.")
_REU = Award("nsf-reu", "training", "university", "Undergraduates apply to a site, and NSF keeps the directory of sites.", link=REU_DIRECTORY)
_BY_PERSON = re.compile(r"\b(submitted (directly )?by (the |an )?individuals?|awards? (are )?(made )?(directly )?to individuals|individuals? (must )?submit(s)? (the |their )?(proposal|application)s?( directly)?|"
                        r"not (by )?the (host |sponsoring )?institution)\b", re.I)
def find(title: str, text: str = "", agency: str = "") -> Award | None:
    """The award a notice is, by the code or program its own title names; None when the table does not know it."""
    nsf = "National Science Foundation" in agency
    if re.search(r"\bSBIR\b|\bSTTR\b|small business (innovation|technology)", title, re.I) and not _CODE.search(title):
        return _CODES["R43"]
    if re.search(r"research experiences for undergraduates|\bREU\b", title, re.I):
        return _REU
    if re.search(r"\bfellowships?\b", title, re.I):
        if nsf and re.search(r"postdoctoral", title, re.I):
            return _NSF_POSTDOC
        if nsf and re.search(r"graduate research fellowship", title, re.I):
            return _NSF_GRFP
        if not _CODE.search(title) and re.search(r"\bgraduate fellowship (program|pilot)", title, re.I) and not _BY_PERSON.search(text):
            return _UNIVERSITY_FELLOWS
    if re.search(r"\brecipients\b", title, re.I) and re.search(r"\bR03\b", title):
        return None   # a small grant for people who hold a K award: the code in the title is theirs, not the notice's
    if re.search(r"audiologist", title, re.I) and re.search(r"dissertation|research fellowship", title, re.I):
        return _AUDIOLOGISTS
    if "NASA" in agency and re.search(r"graduate research opportunit|future investigators in nasa", title, re.I):
        return _NASA_GRADUATES
    for rule, award in ((r"lasker clinical research scholar", _LASKER), (r"\bDP5\b|early independence award", _EARLY_INDEPENDENCE), (r"\bGEMSSTAR\b", _CLINICIANS_IN_AGING)):
        if re.search(rule, title, re.I):
            return award
    if nsf and re.search(r"mid-?career advancement", title, re.I):
        return _MIDCAREER
    found = _CODE.search(title)
    if found and _CODES[found[1]].submits == "sponsor" and (only := re.search(r"\b(audiologist|dentist)s?\b", title, re.I)):
        return replace(_CODES[found[1]], whom=f"{only[1].lower()}s: {_CODES[found[1]].whom}", needs="profession")
    if found and found[1] == "K22" and re.search(r"\bintramural\b", title, re.I):
        return _NIH_FELLOWS
    return _CODES[found[1]] if found else None


_TRAINS = (("undergraduate", r"\bT34\b|\bundergraduate"), ("graduate", r"\bpredoctoral|\bgraduate (?:research|student|training)|\bmedical scientist training"), ("postdoctoral", r"\bpostdoctoral|\bK12\b|\bKL2\b"), ("entry", r"\bpost-?bac"))


def trains(title: str) -> tuple[str, ...]:
    """The levels a training program's own title says it trains: a university applies, and these are the people it takes."""
    return tuple(level for level, rule in _TRAINS if re.search(rule, title, re.I))


def by_person(text: str) -> str:
    """The sentence that says a person sends the application, or ""."""
    return next((s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if _BY_PERSON.search(s) and not re.search(r"\bnot (be )?submitted by individuals?|individuals? (may|can)not\b", s, re.I)), "")


_ONE = re.compile(r"\bsingle[- ]source\b|\bsole[- ]source\b", re.I)
_ONE_SAID = re.compile(r"\b(?:only|sole) (?:eligible )?(?:applicant|entity|institution|organization)\b(?! types?).{0,40}\b(?:is|that is)\b|\bonly the [^.]{3,90}\bis eligible\b|^sole[- ]source\b|\bintent(?:ion)? to (?:issue|make|award) a (?:single|sole)[- ]source\b", re.I)
_HOLDERS = re.compile(r"\b(?:limited|restricted) to [^.]{0,80}\b(?:recipients?|awardees?|grantees?|scholars)\b|\b(?:current|existing|previous) (?:\w+[ -]){0,6}(?:award )?(?:recipients?|awardees?|grantees?)\b|\bcurrently (?:supported|funded)\b|\bpreviously selected under\b|"
                      r"\bonly the following [^.]{0,60}\bawardees\b|\brecipient of an existing\b|\bsupported K01\b", re.I)


def closed_to(title: str, text: str) -> tuple[str, str]:
    """(who else is shut out, the sentence that says so): "one" for a notice written for one applicant, "holders" for one open only to those
    already funded or already partners, "some" for one that takes a class of organizations, "" for the rest. "Limited competition" in
    a title says only that there is a limit, never which (science audit 2, N11)."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n", text) if p.strip()]
    said = next((p for p in parts if _ONE_SAID.search(p)), "")
    if said or _ONE.search(title):
        return "one", said or title
    if re.search(r"\baffiliated partner\b", title, re.I):
        return "holders", title
    if re.search(r"\blimited competition\b", title, re.I):
        if re.search(r"\brenewal of existing\b|\bcontinuation of\b|\brecipients\b", title, re.I):
            return "holders", title
        held = next((p for p in parts if _HOLDERS.search(p)), "")
        return ("holders", held) if held else ("some", title)
    return "", ""


_STEP = re.compile(r"\b(?:notices? of intent|letters? of intent|preliminary proposals?|pre-?proposals?|pre-?applications?|white papers?|concept papers?|step[- ]?(?:1|one) proposals?)\b", re.I)
_MUST = re.compile(r"\b(?:mandatory|required|must|only those invited|step[- ]?(?:1|one) proposals?)\b(?!.*\boptional\b)", re.I)   # NASA's two-step calls take no full proposal without the first


# NIH's usual receipt dates for new applications, by kind of award. They are the general calendar: a notice can set its own.
def usual_left(title: str, today: str, ends: str) -> bool:
    """Whether any of NIH's usual due dates for this kind of award is still to come before the notice ends."""
    said = usual_dates(title)
    days = [(_MONTHS.index(m[:3]) + 1, int(d)) for m, d in re.findall(r"([A-Z][a-z]+) (\d+)", said)]
    return any(today <= f"{year}-{month:02}-{day:02}" <= ends for year in range(int(today[:4]), int(ends[:4]) + 1) for month, day in days)


_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_USUAL = {"F": "April 8, August 8 and December 8", "K": "February 12, June 12 and October 12", "T": "January 25, May 25 and September 25", "R01": "February 5, June 5 and October 5",
          "R03": "February 16, June 16 and October 16", "R21": "February 16, June 16 and October 16", "R15": "February 25, June 25 and October 25"}


def usual_dates(title: str) -> str:
    """NIH's usual due dates for the code in the title, or ""."""
    code = re.search(r"\b(R01|R03|R21|R15|F3[0-3]|K\d\d|T3[245])\b", title)
    return "" if not code else _USUAL.get(code[1]) or _USUAL.get(code[1][0], "")


def first_step(text: str, dates: Callable[[str], list[str]]) -> dict[str, Any] | None:
    """An earlier step with its own date, such as a required notice of intent: {day, must, quote}. The closing date alone would let a
    person miss it (science audit 2, N9)."""
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n", text):
        if _STEP.search(part) and re.search(r"\b(?:due|deadline|submitted by|no later than|by)\b", part, re.I) and (days := dates(part)):
            return {"day": min(days), "must": bool(_MUST.search(part)), "quote": part.strip()[:280]}
    return None
