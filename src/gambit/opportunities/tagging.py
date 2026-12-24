"""Read a posting's facts from its own words (2026-12-23). Rules only: no network, no AI, nothing guessed.

Every fact keeps the sentence it came from. A skill is *required* or *preferred* only when the heading above it, or its own
sentence, says so; otherwise it is *mentioned*. What the posting does not state stays unknown."""

from __future__ import annotations

import html as html_text
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from typing import Any

from gambit.opportunities.degrees import doctor_kinds
from gambit.opportunities.taxonomy import BY_KEY, DISCIPLINES, SKILLS, STATES, STUDIES, names, pattern

MAX_QUOTE = 280
LONGEST_LINE = 1_500   # a longer one is read in parts: no rule may be asked to look through a page without a full stop
Line = tuple[str, str]   # (text, "" | "required" | "preferred")

_REQUIRED = re.compile(r"\b(require\w*|qualifications?|must[- ]haves?|what you.{0,12}(need|bring)|who you are|you have|about you|"
                       r"we.re looking for|minimum|basic|ideal candidate|experience|education|essential|should have|skills)\b", re.I)
_PREFERRED = re.compile(r"\b(prefer\w*|nice[- ]to[- ]haves?|bonus|an? (?:big |strong |definite |huge |major |real |great |added )?plus(?=\W*(?:$|[.;,)!]|but\b|for\b|though\b))|(?:is|are|be|considered) an? (?:\w+ ){0,2}plus|pluses|plus$|desir\w*|great if|stand out|even better|ideally)\b", re.I)
_MIXED = re.compile(r"\b(?:qualifications?|requirements?|required|must[- ]haves?|need)\b\W*(?:&|and|/|\+|or)\W*(?:\w+ )?(?:nice|prefer|bonus|desir|plus)", re.I)   # one list for both: nothing in it is called optional
_OTHER = re.compile(r"\b(about (us|the (company|team|role))|benefits?|perks?|compensation|what you.{0,6}(do|work)|responsibilit\w*|the role|"
                    r"overview|duties|equal opportunity|why|how you|location|working)\b", re.I)


class _Lines(HTMLParser):
    BLOCK = frozenset("p li div br h1 h2 h3 h4 h5 h6 ul ol tr td section".split())
    SKIP = frozenset("script style".split())

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[tuple[str, bool]] = []
        self.buf: list[str] = []
        self.bold = self.plain = 0
        self.depth = self.skip = 0
        self.head = self.seam = False

    def flush(self) -> None:
        text = " ".join("".join(self.buf).split())
        text = re.sub(r"(?<=[a-z)][.;:!?])(?=[A-Z][a-z])", " ", text)   # "eligibility.Foreign": a tag stood between the sentences
        if text:
            self.out.append((text, self.head or (self.bold > 0 and self.plain == 0)))
        self.buf, self.bold, self.plain, self.head = [], 0, 0, False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.seam = True
        if tag in self.BLOCK:
            self.flush()
        self.head = self.head or bool(re.fullmatch(r"h[1-6]", tag))
        self.depth += tag in ("b", "strong")
        self.skip += tag in self.SKIP

    def handle_endtag(self, tag: str) -> None:
        self.seam = True
        if tag in self.BLOCK:
            self.flush()
        self.depth = max(0, self.depth - (tag in ("b", "strong")))
        self.skip = max(0, self.skip - (tag in self.SKIP))

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.seam and self.buf and self.buf[-1][-1:].islower() and data[:1].isupper():
            data = " " + data   # "Eligible Applicants</b>Indian": a tag stood between the words
        self.seam = False
        self.buf.append(data)
        n = len(data.strip())
        self.bold, self.plain = self.bold + (n if self.depth else 0), self.plain + (0 if self.depth else n)


def lines(html: str, heads: bool = False) -> list[Line]:
    """The posting as short lines, each with the strength its nearest heading gives it. Headings are dropped, or kept with the
    strength "head": pay, visa rules and the place of work are often written as one."""
    parser = _Lines()
    parser.feed(html or "")
    parser.close()
    parser.flush()
    out: list[Line] = []
    strength = ""
    for text, head in parser.out:
        if (head or text.endswith(":")) and len(text) <= 90:
            strength = "" if _MIXED.search(text) else "preferred" if _PREFERRED.search(text) else "required" if _REQUIRED.search(text) and not _OTHER.search(text) else ""
            if heads:
                out.append((text, "head"))
            continue
        for sentence in re.split(r"(?<=[.!?;])(?<!\bPh\.)(?<!\bi\.e\.)(?<!\be\.g\.)(?<!\bDr\.)\s+(?=[A-Z0-9])", text):
            out += [(part, strength) for part in _parts_of(sentence)]
    return out


_INDUSTRY = re.compile(r"\b(pharmaceuticals?|biotech\w*|medical devices?|food|cosmetics?|diagnostics?|aerospace|automotive|semiconductors?|MEMS|life sciences?|environmental|defense|healthcare|chemicals?|petrochemical)\b", re.I)


def _industries(text: str) -> bool:
    """A list of the industries a person may come from says nothing of the field: "pharmaceutical, food, medical device or related"."""
    return len({m[0].lower()[:6] for m in _INDUSTRY.finditer(text)}) >= 3 or bool(re.search(r"\blicen[sc]e\w*\b|\bcertifi(?:cation|ed)\b", text, re.I))


def _parts_of(text: str) -> list[str]:
    out = []
    while len(text) > LONGEST_LINE:
        at = text.rfind(" ", 0, LONGEST_LINE)
        at = at if at > 0 else LONGEST_LINE
        out.append(text[:at])
        text = text[at:].lstrip()
    return [*out, text] if text else out


@dataclass(frozen=True)
class Tag:
    facet: str
    value: str
    strength: str = "mentioned"   # required | preferred | mentioned | title
    quote: str = ""


@dataclass
class Reading:
    tags: list[Tag] = field(default_factory=list)
    degree: tuple[str, str, bool] = ("", "", False)            # lowest accepted, quote, firm (no "or equivalent")
    pay: tuple[float, float, str, str, str] | None = None      # min, max, currency, period, quote
    pay_lines: tuple[str, ...] = ()                            # every line the pay came from, when a posting has several levels
    years: tuple[int, str] | None = None                       # least years asked for, quote
    by_degree: dict[str, int] = field(default_factory=dict)    # years asked for with each degree it gives a number for
    at_most: tuple[int, str] | None = None                     # the most years of experience it takes, its line
    most_by: dict[str, int] = field(default_factory=dict)      # the same for one degree: "a PhD with no more than 3 years"
    year_lines: tuple[str, ...] = ()                           # the lines those came from
    limits: list[tuple[str, str]] = field(default_factory=list)  # (kind, quote): nationality, clearance, permission to work
    degree_wish: tuple[str, str] | None = None                 # a degree it only prefers, its line
    shut_out: tuple[tuple[str, ...], str] | None = None        # (degrees whose holders are refused, and "phd_student"; its line)
    times: dict[str, int] = field(default_factory=dict)        # how many lines name each field
    studying: tuple[tuple[str, ...], str] | None = None        # (the students it takes: bachelors | masters | phd, its line)
    doctors: tuple[str, ...] = ()                              # which professional doctorates it names: physician, pharmacist ...
    takes_md: bool = False                                     # a posting that asks for a PhD says a medical degree will do


def _quote(text: str) -> str:
    return text if len(text) <= MAX_QUOTE else text[:text.rfind(" ", 0, MAX_QUOTE)] + " \u2026"   # cut at a word, and said


def _needed_years(text: str) -> str:
    """The line without a part that is only preferred: "BS with 4 years (MS preferred)"."""
    if not _PREFERRED.search(text):
        return text
    text = "".join(" " * len(p) if p.startswith("(") and re.search(r"\bprefer", p, re.I) else p for p in re.split(r"(\([^()]*\))", text))
    return "".join(" " * len(p) if re.search(r"\bpreferred\b", p, re.I) else p for p in re.split(r"([;,.])", text))


# Subjects wider than a field, from a line about degrees: "biology" standing alone, never the end of "molecular biology".
_ALONE = r"(?:^|[,;:/(&•-]|\b(?:in|or|and|of|the|a|an|as|e\.g\.|with|including|related|either|any|field|applied))\s*$"
_STUDY = tuple((t.key, pattern(t)) for t in STUDIES)


def studies_in(text: str) -> list[str]:
    return [key for key, rule in _STUDY if any(re.search(_ALONE, text[:m.start()], re.I) for m in rule.finditer(text))]


_RANK = {"title": 3, "required": 2, "preferred": 1, "mentioned": 0}


_PARTS = re.compile(r";|\((?=[^)]*prefer)|,\s+(?!and\b|or\b)(?=(?:[\w+#/.-]+ ){1,5}(?:strongly |highly )?preferred\b)")
MANY_FIELDS = 4   # a line naming this many fields is a list of examples, not a subject


# "National Cancer Institute" in a notice says who pays, not what it is about.
# What an employer says of itself is not what one job is about: a food laboratory's "leader in pharmaceutical testing" (science audit 2, N14).
_EMPLOYER = re.compile(r"\bnetwork of companies\b|\b(?:is|are) (?:a|an|the|one of the) (?:[\w-]+ ){0,6}(?:leader|company|companies|provider|organi[sz]ation|startup|institute|laboratory network|manufacturer)\b|\bour mission\b|\bfounded in\b|\bheadquartered\b|"
                       r"\bhas grown from\b|\bemployees\b.{0,40}\b(?:countries|worldwide|laboratories)\b|\bportfolio of (?:over|more than) \d|\bwe.ve proven our model\b|\bat [A-Z]\w+, we(?:.re| are)\b", re.I)
INSTITUTES = re.compile(r"\b(?:Research Opportunities in (?:Space and )?Earth (?:and Space )?Sciences?|A is Earth Science|(?:Astrophysics|Heliophysics|Planetary Science|Earth Science|Biological and Physical Sciences)(?:, (?:and )?(?:Astrophysics|Heliophysics|Planetary Science|Earth Science|Biological and Physical Sciences))+)|\b(?:National (?:Institutes?|Cent(?:er|re)s?|Library|Council|Academ(?:y|ies)) (?:of|for|on) (?:(?:the|and|of|on|for|in|[A-Z][\w-]*)\b,? ?){1,16}|National (?:Science Foundation|Cancer Institute|Eye Institute|"
                        r"Human Genome Research Institute|Heart, Lung,? and Blood Institute)|Helping (?:to )?End Addiction Long-term|Office of (?:Science|Research)(?: [A-Z][\w-]*)*)(?:\s?\([A-Z]{2,8}\))?")


def term_hits(rows: Iterable[Line], title: str = "", blank: re.Pattern[str] | None = None) -> dict[str, tuple[str, str, int]]:
    """term key -> (strongest strength, its quote, number of lines naming it). ``blank`` is taken out before reading, never from the quote."""
    found: dict[str, tuple[str, str, int]] = {}
    for text, strength in ([(title, "title")] if title else []) + list(rows):
        parts = _PARTS.split(text) if strength != "title" and _PREFERRED.search(text) else []   # "Python; Docker is a plus": only Docker is optional
        optional = " ; ".join(p for p in parts if _PREFERRED.search(p))
        seen = blank.sub(" ", text) if blank else text
        fields = [t for t in DISCIPLINES if names(t, seen)] if strength == "title" or not _industries(seen) else []
        for term in (*(fields if len(fields) < MANY_FIELDS or strength == "title" else ()), *SKILLS):
            if term.kind == "discipline" or names(term, seen):
                use = "preferred" if optional and names(term, optional) else strength or "mentioned"
                old = found.get(term.key)
                n = (old[2] if old else 0) + 1
                found[term.key] = (use, _quote(text), n) if old is None or _RANK[use] > _RANK[old[0]] else (*old[:2], n)
    return found


# "LC-MS" is an instrument and "master our tools" is a verb: neither is a degree, so both are blanked before reading.
_NOT_DEGREE = re.compile(r"\b(?:LC|GC|ICP|MALDI|HR|HPLC|UPLC|IM|CE|AP|HRAM|Q-?TOF|ESI)[-/ ]?MS(?:[-/]MS)?\b|\bMS[-/]MS\b|\bMS (?:Office|Excel|Word|Teams)\b|\b[A-Z]\w{1,9}-MS\b|\bMS-[A-Z]\w{1,12}\b|\bmaster(?:ing)? (?!of |degree|\(|or |and |in )", re.I)
_PHD = re.compile(r"\bPh\.?\s?D\b\.?|\bdoctora(l|te)\b", re.I)
_MD = re.compile(r"\bM\.?D\.?(?=\W|$)|\bDoctor of (?:Medicine|Veterinary Medicine|Osteopathic Medicine|Pharmacy|Dental)\b|\b[Mm]edical (?:degree|[Dd]octor(?:ate)?)\b|\bPharm\.?[\s-]?D\b|\bD\.?V\.?M\b|\bD\.O\.|\bMBBS\b")
_BOTH = re.compile(r"\bM\.?D\.?\s?[/-]\s?Ph\.?\s?D\.?", re.I)   # one degree programme: "MD or MD/PhD" still asks for an MD
_ASSOCIATE = re.compile(r"\b[Aa]ssociate(?:['’]?s)? of (?:[Aa]pplied )?(?:[Ss]cience|[Aa]rts)\b|\b(?:AA|AS|AAS) in [A-Z]|\b[Aa]ssociate(?:['’]?s)?,? (?:or higher,? )?[Dd]egree\b|(?<!esearch )(?<!cientific )(?<!linical )\b[Aa]ssociate['’]s?(?=,| or\b|/| in\b)|\b[Aa]ssociate(?= or [Bb]achelor)|\b[Bb]achelors?/[Aa]ssociates?\b|\bA\.A\.(?:S\b)?|\bA\.S\.|"
                        r"\bAAS\b|\bAA(?:/| or )(?:AS|BA|BS)\b|\bAS(?:/| or )(?:BS|BA)\b|\b(?:AA|AS|AAS) [Dd]egree\b")
_SCHOOL = re.compile(r"\bhigh[ -]?school (?:diploma|degree|education|graduate|or (?:equivalent|GED))|\bH\.?S\.? (?:diploma|degree|or GED)|\bGED\b|\bsecondary education diploma\b", re.I)
_ADVANCED = re.compile(r"\b[Aa]dvanced (?:scientific |technical |life science )?degree|\b[Gg]raduate degree")
_MS = re.compile(r"\b[Mm]aster[’']?s\b|\b[Mm]aster (of|degree)|\bMasters?\b(?=\s*[(,/&]|\s+(?:or|and)\b)|\bM\.?S\.?c?\b|\bM\.?Eng\b|\bMPH\b|\bM\.P\.H|\b[Pp]hysician [Aa](?:ssociate|ssistant)|\b[Nn]urse [Pp]ractitioner|\bD\.?N\.?P\b")
_BS = re.compile(r"\b[Bb]achelor|\bB\.?S\.?c?\b|\bB\.?A\.?(?=[ /,.])|\bB\.?Eng\b|\b(undergraduate|college|university|four-year|4-year) degree\b")
_ANY_DEGREE = re.compile(r"^(?:an? |have an? |hold an? )?degree in\b|\bor (?:an? )?degree in\b", re.I)
_DEGREE_WORDS = re.compile(r"\b(degree|require\w*|in|with|or|and|years?|"
                           r"experience|pursuing|enrolled|candidate|student|equivalent|preferred|diploma|GED)\b|/", re.I)
# a line that opens with the degree is a requirement whatever its heading is called
_OPENS = re.compile(r"^\W*(?:(?:an? |the |have |has |hold |holds |holding |must have |possess |completed |recent |minimum(?: of)?:? |requires? |required:? |education[^:]{0,20}: |"
                    r"[A-Z][\w &]{0,24}: |strong )\W*){0,6}(?:Ph\.?\s?D|doctora|Pharm\.?D|M\.?D\b|master[’']?s|M\.?S\.?c?\b|bachelor|B\.?[AS]\.?c?\b|associate|high school|HS\b|AS\b|AA\b|GED\b|medical degree|advanced|graduate|degree in|undergraduate degree|university degree|college degree)", re.I)
_PEOPLE = re.compile(r"\bPh\.?\s?D[- ]level (?:scien|research|staff|statis|comput)\w*|\b(?:into|toward|towards|for) (?:an? |your |the )?(?:Ph\.?D|graduate|doctoral)(?: program| school)\b|\b(?:alongside|mentor\w*|supervis\w*|manag(?:e|ing)|lead|support\w*) (?:\w+ ){0,3}(?:PhD|Ph\.D|doctoral|master)|\b(?:with|from) (?:\w+ ){0,3}(?:PhD|Ph\.?D\.?|doctoral|master[’']?s)(?:[- ]level)? (?:students?|candidates?|scientists?|researchers?|colleagues|staff|teams?|experts?|programs?)\b", re.I)
_FLEX = re.compile(r"\bor (an? )?(equivalent|comparable|commensurate|extensive)(?! degree)|\bequivalent (work |practical |industry |industrial(?:/\w+)? |hands-on )?experience|or relevant experience|"
                   r"\bor (?:at least |a minimum of |more than )?\d+\+?\s*(?:\+|or more)?\s*years|PhD-level|or comparable training|\bwithout an? (?:Ph\.?\s?D|doctorate|degree|master|bachelor)", re.I)
_ENROLLED = re.compile(r"\b(currently (enrolled|pursuing)|(?:current|active) enrol?lment in (an? )?|(enrolled|pursuing|working towards?|progress towards?|candidate for) (in )?(an? |your )?|"
                       r"(rising|current) (sophomore|junior|senior|undergrad\w*|graduate student)|(undergraduate|graduate|PhD|master'?s) (student|candidate)s?)\b", re.I)


_INSTRUMENT = re.compile(r"spectromet|chromatogra|HPLC|UPLC|\bLC\b|\bMS[-/]MS\b|fragmentation|proteomic|metabolomic|\bnative MS\b", re.I)
_MS_ALONE = re.compile(r"(?<![/&])(?<!\bBS or )(?<!\bBS, )(?<!\bPhD or )(?<!\ban )(?<!\bPh\.D\. or )\bMS\b(?!\s*(?:/|&|degree|in\b|or\b|and (?:PhD|BS)|with \d|\+?\s*\d))")


_SIMULATED = re.compile(r"molecular dynamics|simulat|coarse[- ]grained|\bQM\b|\bDPD\b|free energy|force fields?|\u5206\u5b50\u52d5\u529b\u5b66", re.I)


def _no_dynamics(text: str) -> str:
    """"MD" beside simulations is molecular dynamics, not a medical degree (re-test, finding 8)."""
    return re.sub(r"(?<![A-Za-z])MD(?![A-Za-z])", " ", text) if _SIMULATED.search(text) else text


def _levels(text: str) -> set[str]:
    text = _no_dynamics(_NOT_DEGREE.sub(" ", text))
    if _INSTRUMENT.search(text) or "MS/MS" in text:
        text = _MS_ALONE.sub(" ", text)   # "high-resolution MS" beside an instrument is mass spectrometry
    text = re.sub(r"(?<=[a-z]), ?MD\b", " ", text)   # "Rockville, MD" is a place
    apart = _BOTH.sub(" MD ", text)
    out = {level for level, shape in (("phd", _PHD), ("md", _MD)) if shape.search(apart)}
    if _MS.search(text) or not out and _ADVANCED.search(text):   # "advanced degree: PhD or PharmD" names the two it means
        out.add("masters")
    if _ASSOCIATE.search(text):
        out.add("associate")
    if _SCHOOL.search(text):
        out.add("school")
    if _BS.search(text) or re.search(r"\bundergrad", text, re.I) or _ANY_DEGREE.search(text):
        out.add("bachelors")
    return out


# "PhD holders are not eligible" shuts people out. It is a rule, and never what the posting asks for (science audit 2, N2).
_REFUSED = re.compile(r"\b(?:not|note) (?:be )?(?:eligible|considered|accepted)\b|\bineligible\b|\b(?:cannot|may not) apply\b", re.I)
_NOT_MEANT = re.compile(r"\bnot aligned (?:with|to)\b|\bnot (?:encouraged|advised|recommended) to apply\b|\bnot (?:intended|suitable|appropriate|a (?:good )?fit) for\b", re.I)
_NOT_NEEDED = re.compile(r"\bnot (?:strictly |necessarily )?(?:required|necessary|needed|essential|a requirement|mandatory)\b|\bno (?:Ph\.?\s?D|degree|doctorate)\b", re.I)
_LACKING = re.compile(r"\bnon-?\s?(?:Ph\.?\s?D\b\.?|degree)|\bwithout (?:an? |the )?(?:Ph\.?\s?D\b\.?|doctorate|(?:advanced |college |university |bachelor[’']?s |master[’']?s )?degree)", re.I)
_STUDYING = re.compile(r"\b(?:currently (?:studying|a student)|(?:enrolled|registered) as an? (?:\w+-?\w* )?student)\b", re.I)


DEGREE_ORDER = ("associate", "bachelors", "masters", "phd", "md")


def shut_out(text: str) -> tuple[str, ...]:
    """Whose applications a line refuses, by degree: "PhD students or holders are not eligible"."""
    if _NOT_MEANT.search(text) and re.search(r"\bPh\.?\s?D", text, re.I):   # "BS to MS level only, and not aligned with PhD level"
        return ("phd",)
    if not _REFUSED.search(text) or _LACKING.search(text) or re.search(r"\bwithout\b", text, re.I):
        return ()
    levels = _levels(text)
    students = bool(re.search(r"\b(?:Ph\.?\s?D|doctoral)\.? (?:students?|candidates?)\b", text, re.I))
    if students and not re.search(r"\bholders?\b|\bdegrees?\b", text, re.I):
        levels -= {"phd"}
    return (*(k for k in ("school", "associate", "bachelors", "masters", "phd", "md") if k in levels), *(("phd_student",) if students else ()))


_ONLY_WISH = re.compile(r"\((?:strongly |highly |much )?(?:preferred|desired|desirable|a plus|nice to have)\)", re.I)   # "(preferred)" is about what stands before it
_WISH_PART = re.compile(r"\([^()]{0,120}\bprefer[^()]{0,200}\)|\s[-–—]\s[^,;]{0,120}\bpreferred\b.*$|\band (?:an? )?[^,;.]{2,60}? (?:is|are) (?:strongly |highly )?preferred\b.*$", re.I)


def _needed(text: str) -> str:
    """The line without the parts that ask for nothing: what is preferred, what is "not required" and what someone may lack. "Preferred"
    takes away only the words it stands with (science audit 3, R7)."""
    if _REFUSED.search(text):
        return ""
    keep: list[str] = []
    wish = False   # whether the part before had a wish cut out of it: "not required" is then about the wish
    text = re.sub(r"(?:,|\band\b)?\s*(?:is |are )?not aligned (?:with|to)\b[^.;]*", "", text, flags=re.I) if _NOT_MEANT.search(text) else text
    if _NOT_MEANT.search(text):
        return ""
    for part in re.split(r";|,?\s+\b(?:but|however|although|though)\b|\s(?=AND\b)", text):
        if _ONLY_WISH.search(part):
            continue
        part, cut = _WISH_PART.subn(" ", part) if re.search(r"\bprefer", part, re.I) else (part, 0)
        if not part.strip():
            continue
        if _NOT_NEEDED.search(part):
            if not _levels(part) and keep and not wish:   # "BA recommended but not required": it is the BA that is not
                keep.pop()
            continue
        if _PREFERRED.search(part):
            bits = re.split(r",\s+(?![^()]*\))", part)
            wished = [n for n, bit in enumerate(bits) if _PREFERRED.search(bit)]
            rest = [bit for n, bit in enumerate(bits) if n not in wished]
            # a list that ends in "preferred" is preferred whole; "minimum of 2 years, QC laboratory preferred" is one wish at the end
            apart = [n for n in wished if _levels(bits[n]) or re.match(r"\W*(?:prefer|ideally)", bits[n], re.I)] == wished or re.search(r"\b(?:required|minimum|at least|must)\b", " ".join(rest), re.I)
            part = ", ".join(rest) if apart and rest else ""
        if part.strip():
            keep.append(_LACKING.sub(" ", part))
        wish = bool(cut)
    return " ; ".join(keep)


_ORDER = {"none": 0, "school": 1, "associate": 2, "bachelors": 3, "masters": 4, "phd": 5, "md": 6}


_OR_LINE = re.compile(r"^\W*or\W*$", re.I)


def _degree(rows: list[Line], student_role: bool) -> tuple[str, str, bool, bool]:
    """(the lowest degree the posting accepts, its line, whether nothing else will do, whether a medical degree will). An alternative in
    the same line counts ("PhD, or MS with 6 years"); a preferred part of a line does not ("Bachelor's; advanced degree preferred").
    Being a student counts only for a student role."""
    found: list[tuple[str, str, bool]] = []
    medical = either = False
    for text, strength in rows:
        either = either or bool(_OR_LINE.search(text)) and len(text) < 6 or bool(re.search(r"\bOR:?\W*$", text)) and bool(_levels(text))
        if strength == "preferred" or _PEOPLE.search(text) or not (_DEGREE_WORDS.search(text) or student_role and _STUDYING.search(text)):
            continue
        levels = _levels(_needed(text))
        if not levels and not (student_role and _STUDYING.search(text)) or not (strength == "required" or _OPENS.search(text) or re.search(r"\b(degree|require|must|pursuing|enrolled|studying|you (?:are|have|hold|bring))\b", text, re.I)):
            continue
        medical = medical or "md" in levels
        if student_role and (_ENROLLED.search(text) or _STUDYING.search(text)):
            low = "none"   # it is for people who are studying: which of them, ``Reading.studying`` says
        else:
            low = min(levels, key=_ORDER.get)
        found.append((low, text, not _FLEX.search(text)))
    # "high school diploma required" and "Bachelor's degree" on another line are both asked for: the second is the one to have
    higher = [] if either else [f for f in found if f[0] != "school"]
    best = min(higher or found, key=lambda f: _ORDER[f[0]], default=None)
    if best and re.search(r"\bdegree,? or (?:with )?(?:at least )?\d+\+? ?(?:years?|yrs?)\b", best[1], re.I):   # "Associate degree or with 1+ years experience"
        best = (best[0], best[1], False)
    swap = any(_COMBINATION.search(t) or re.search(r"\b(?:experience|years?)\b[^.;]{0,60}\b(?:substitut\w*|in lieu of|in place of)\b|\bsubstitut\w*\b[^.;]{0,60}\b(?:degree|education)\b", t, re.I) for t, _ in rows)   # "3 years may substitute for degree"
    return (best[0], _quote(best[1]), best[2] and not swap, medical and best[0] == "phd") if best else ("", "", False, False)


_FRANCS = re.compile(r"\b(?:monthly|subsistence) (?:net )?(?:stipend|allowance) of (?:either )?(\d[\d,]{2,6})(?: or (\d[\d,]{2,6}))? Swiss Francs\b(?=.{0,20})", re.I)   # CERN's own words
_SALARY = re.compile(r"\b(compensation(?=:)|salary|salaries|base pay|pay (range|rate|scale)|(compensation|hiring) (range|band)|hourly|per hour|stipend|wages?|pays)\b|/ ?(hr|hour|yr|year)\b", re.I)
_PAY_WORDS = re.compile(_SALARY.pattern + r"|\b(compensation|per (year|annum)|annual\w*|rate)\b", re.I)
_NOT_PAY = re.compile(r"\b(budgets?|revenue|reimburs\w*|relocation|allowance|tuition|premiums?|401|donat\w*|raised|funding|grants?|awards?|referral|sign[- ]?on|signing|learning|wellness|education\w*|"
                      r"per diem|bonus(es)?|credits?|million|billion)\b", re.I)
_TERMS = re.compile(r"\b(full|part)[- ]time\b|\bremote\b|\bhybrid\b|\bon-?site\b|\+ ?(bonus|equity)\b", re.I)
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d\d)?|\d+(?:\.\d+)?"
_UNIT = r"(?:\s*(?:USD|/ ?(?:yr|hr|hour|year)))?"
_CUR = r"CAD\s?\$?|CA\$|US\$|\$|€|£|USD\s?\$?"
_SIGNS = {"€": "EUR", "£": "GBP"}
_LABELLED = re.compile(r"^[^$€£]{0,60}[:–-] ?(?:CAD |US)?\$ ?\d[\d,.]+(?:k)? ?/? ?\(?(?:annual(?:ly)?|yearly|per year)\)?\.?$", re.I)   # "Research Intern, PhD: $140,000 (Annually)"
_PAY = re.compile(rf"(?:(?P<cur>{_CUR})\s?(?P<a>{_NUM})(?P<ak>k)?{_UNIT}|(?P<a2>\d{{2,3}},\d{{3}}) USD)\s*(?:-|–|—|to|and)\s*(?:{_CUR})?\s?(?P<b>{_NUM})(?P<bk>k)?", re.I)
_AMOUNT = re.compile(rf"(?P<cur>{_CUR})\s?(?P<a>{_NUM})(?P<ak>k)?", re.I)
Pay = tuple[float | None, float | None, str, str, str]


def _currency(sign: str | None) -> str:
    sign = (sign or "").strip().upper()
    return "CAD" if sign.startswith("CA") else _SIGNS.get(sign, "USD")


def _number(text: str, k: str | None) -> float:
    return float(text.replace(",", "")) * (1000 if k else 1)


def _period(text: str, high: float) -> str:
    """hour, month or year, or "" when the amount cannot be that kind of pay."""
    if re.search(r"\b(hour|hourly)\b|/ ?hr\b", text, re.I) and high < 1000:
        return "hour" if high >= 7 else ""
    if re.search(r"\bmonth", text, re.I) and high < 40_000:
        return "month" if high >= 500 else ""
    return "year" if 10_000 <= high <= 2_000_000 else ""


def _ranges(text: str, before: str) -> list[Pay]:
    said = _SALARY.search(text) or _SALARY.search(before)
    if not (said or _PAY_WORDS.search(text) or _PAY_WORDS.search(before) or (_TERMS.search(text) and len(text) <= 90)) or (_NOT_PAY.search(re.sub(r"\+ ?bonus", "", text, flags=re.I)) and not said):
        return []
    out = []
    for m in _PAY.finditer(text):
        low, high = _number(m["a"] or m["a2"], m["ak"]), _number(m["b"], m["bk"] or (m["ak"] if not m["bk"] and float(m["b"].replace(",", "")) < 1000 else None))
        if m["bk"] and not m["ak"] and low < 1000:
            low *= 1000   # "$120-150k"
        period = _period(text if re.search(r"hour|/ ?hr|month", text, re.I) else f"{before} {text}", high)
        if period and low <= high:
            out.append((low, high, _currency(m["cur"]), period, _quote(text)))
    return out


def _single(text: str) -> Pay | None:
    """One amount: a fixed pay, or its floor ("starts at") or ceiling ("up to"). Two amounts in one line could be two jobs."""
    found = list(_AMOUNT.finditer(text))
    if len(found) != 1 or not _SALARY.search(text) and not re.search(r"\bper (year|annum|month)\b", text, re.I) or _NOT_PAY.search(text):
        return None
    n = _number(found[0]["a"], found[0]["ak"])
    period = _period(text, n)
    if not period:
        return None
    lead = text[:found[0].start()]
    low, high = (n, None) if re.search(r"\b(minimum|starts?|starting|at least|from)\b", lead, re.I) else (None, n) if re.search(r"\b(up to|maximum|as much as)\b", lead, re.I) else (n, n)
    return low, high, _currency(found[0]["cur"]), period, _quote(text)


def pays_in(rows: Iterable[Line]) -> list[Pay]:
    """The pay the posting states: one amount or range, or one for each level when they follow one another."""
    rows = list(rows)
    listed = [(m, _quote(t)) for t, _ in rows if _LABELLED.search(t) and (m := _AMOUNT.search(t)) and _number(m["a"], m["ak"]) >= 10_000]
    if len(listed) > 1:   # one line for each level, or a minimum and a maximum
        return [(n, n, _currency(m["cur"]), "year", q) for m, q in listed for n in (_number(m["a"], m["ak"]),)]
    before, out, gap = "", [], 0
    for text, _ in rows:
        francs = _FRANCS.search(text)
        if francs and not out and re.search(r"month", text, re.I):
            low, high = _number(francs[1], None), _number(francs[2] or francs[1], None)
            return [(min(low, high), max(low, high), "CHF", "month", _quote(text))]
        found = _ranges(text, before[-200:])
        if found and (not out or found[0][2:4] == out[0][2:4]):
            out, gap = [*out, *found], 0
        elif out:
            gap += 1
            if gap > 1 or found:
                break
        before = f"{before} {text}"[-400:]
    if not out:
        one = next((p for p in (_single(t) for t, _ in rows) if p), None)
        out = [one] if one else []
    return out


def pay_in(rows: Iterable[Line]) -> Pay | None:
    """The whole span of what the posting pays, with the first line that says it."""
    found = pays_in(list(rows))
    if len(found) < 2:
        return found[0] if found else None
    return min(p[0] for p in found), max(p[1] for p in found), *found[0][2:]


# Where the work happens, only from a line about this job: "on-site gym" and "on-site service to customers" are not.
_DAYS = r"([1-5]|one|two|three|four|five)(?:\s?(?:-|–|to|or)\s?([1-5]|two|three|four|five))?(?:\+? days?|x)(?: per | a | each |/ ?)(?:work ?)?week"
_THERE = r"(?:on-?site|in[- ]person|in[- ](?:the |our )?office)"
_JOB = r"(?:role|position|job|internships?|co-?op|opportunity|candidate)"
_DAYS_THERE = re.compile(rf"{_DAYS}.{{0,40}}\b{_THERE}|\b{_THERE}\b.{{0,40}}?{_DAYS}", re.I)
_ON_SITE = re.compile(rf"\b{_JOB}\b[^.;]{{0,60}}\b{_THERE}\b(?! (?:service|support|interview))|\bon-?site (?:\w+ )?{_JOB}\b|100% on-?site|\bwork(?:ing)? (?:full[- ]time |primarily |fully )?(?:on-?site|in[- ]person)\b|"
                      rf"^(?:work )?location\b.{{0,40}}\bon-?site\b|^[\w ,.]{{3,40}}(?: ?[-–] ?| ?\()on-?site\)?$|\(on-?site in [^)]+\)|\bwork full[- ]time,? on-?site\b|\bweek,? on-?site in\b|\bregular (?:in[- ]person|on-?site) attendance", re.I)
_HYBRID = re.compile(rf"\bhybrid (?:\w+ )?(?:{_JOB}|work|schedule|model|flexibility|arrangement)\b|\b{_JOB}\b[^.;]{{0,30}}\bhybrid\b(?! (?:capture|cloud|environment))|\bhybrid\b.{{0,40}}\b(?:days|office|on-?site)|^(?:work )?location\b.{{0,40}}\bhybrid\b", re.I)
_REMOTE = re.compile(rf"\b(?:fully|100%) remote\b|\bremote (?:\w+ )?{_JOB}\b|\b{_JOB} (?:is|can be) (?:\w+ ){{0,3}}remote\b", re.I)
_NOT_THE_JOB = re.compile(r"\b(gym|meals?|lunch\w*|snacks?|catering|parking|childcare|fitness|interviews?|will be discussed|some teams|certain (?:teams|roles)|will consider|not (?:be )?(?:a )?(?:fully )?remote|community|customers?)\b", re.I)
_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def work_in(title: str, rows: Iterable[Line]) -> tuple[str, str]:
    """("onsite" | "hybrid" | "remote", its line), or ("", "") when the posting does not say or says two things."""
    found: dict[str, str] = {}
    rows = list(rows)
    for text, _ in rows:   # the employer's own marker for job sites
        m = re.search(r"#LI-(hybrid|on-?site|remote)\b", text, re.I)
        if m:
            return m[1].lower().replace("-", ""), _quote(text)
    if re.search(r"\bon-?site\b", title, re.I):
        return "onsite", title
    for text, _ in rows:
        if _NOT_THE_JOB.search(text):
            continue
        days = _DAYS_THERE.search(text)
        n = max((_COUNT.get(d.lower()) or int(d) for d in days.groups() if d), default=0) if days else 0
        kind = "hybrid" if _HYBRID.search(text) or 0 < n < 5 else "onsite" if n == 5 or _ON_SITE.search(text) else "remote" if _REMOTE.search(text) else ""
        if kind:
            found.setdefault(kind, _quote(text))
    if "hybrid" in found:
        return "hybrid", found["hybrid"]
    return next(iter(found.items())) if len(found) == 1 else ("", "")


_NUMBER = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split(), 1)}
_YEARS = re.compile(r"\b(\d{1,2})\s*(?:\+|or more|(?:-|–|to)\s*\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b|\b(\d{1,2})\+(?= with\b)|\b(" + "|".join(_NUMBER) + r")(?: ?\(\d{1,2}\+?\))?(?: or more| plus)?\s*\+?\s*(?:years?|yrs?)\b", re.I)
_NOT_ASKED = re.compile(r"\b(?:within (?:the )?(?:past|last)|(?:in|over|during) the (?:past|last|next)|past|last|up to|less than|fewer than|no more than|not more than|maximum of|under|break of) (?:\w+ )?$", re.I)
_TERM = re.compile(r"\bwithin (?:one|two|three|\d) years?\b|\bin (?:one|two|three|\d) years? (?:of|after|from)\b|\bfixed[- ]term\b|\b(?:one|two|three|four|five|\d)[- ]years? (?:term|contract|position|appointment|fellowship|program|commitment|duration)\b|\b(?:term|contract|appointment|commitment|duration|position|funding|support)\b[^.;]{0,30}\b(?:of|for|is|to|up to) (?:up to )?(?:one|two|three|four|five|\d)(?: ?[-–] ?\d)? years?\b|"
                   r"\bcommit to\b|\bsince (?:completing|graduation|receiving)\b", re.I)
_BIOGRAPHY = re.compile(r"\b(?:he|she|they|who|dr\.? \w+|[A-Z][a-z]+ [A-Z][a-z]+) (?:has|have|brings?|had) (?:over |more than |nearly |almost )?\d", re.I)


def _asked(text: str, zero: bool = False) -> list[tuple[int, int]]:
    """(position, years) for each number of years the line asks for, leaving out "within the past 3 years" and "up to 2 years".
    ``zero`` keeps "0-3 years", which says that none are needed."""
    if _BIOGRAPHY.search(text):
        return []
    found = [(m.start(), _NUMBER[m[3].lower()] if m[3] else int(m[1] or m[2])) for m in _YEARS.finditer(text) if not _NOT_ASKED.search(text[:m.start()])]
    return [(at, n) for at, n in found if (0 if zero else 1) <= n <= 25]


_SHAPES = (("phd", _PHD), ("md", _MD), ("masters", _MS), ("masters", _ADVANCED), ("bachelors", _BS), ("associate", _ASSOCIATE), ("school", _SCHOOL))
_BESIDE = re.compile(r"\b(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2})?\s*\+?\s*(?:years?|yrs?)?\s*\(([^()]{2,30})\)")

# "3 years may substitute for a degree", "two years are equivalent to one year of college": an exchange, never what the job asks for
_EXCHANGE = re.compile(r"\bsubstitut\w*|\bin lieu of\b|\b(?:is|are) (?:considered )?equivalent to\b", re.I)
_ONE_DEGREE = re.compile(r"(?:an? )?(?:Ph\.?\s?D\.?|M\.?D\.?|doctorate|Pharm\.?D|(?:master|bachelor|associate)[’']?s?(?: degrees?)?|M\.?S\.?|B\.?[SA]\.?|BS/BA|advanced degree)", re.I)
_OR_WITH = re.compile(r"\bor (\d{1,2})\s*\+?\s*(?:years?|yrs?)? with (?:an? )?(.{2,18}?)(?=[),.;]|$)", re.I)   # "8+ years (or 6+ years with a PhD)"
_NONE_NEEDED = re.compile(r"\bwith (?:an? )?(.{2,24}?),? no (?:prior |previous )?experience\b", re.I)
_FOR_THOSE = re.compile(r"\b(\d{1,2}|" + "|".join(_NUMBER) + r")\+?\s*(?:years?|yrs?)\b[^;,.]{0,60}?\bfor (?:candidates|those|applicants|people) (?:with|holding) (.{3,40}?)(?=\bor\b|[;,.(]|$)", re.I)


def _asks_only(text: str) -> str:
    """The line with every such exchange blanked, bracket by bracket and clause by clause, so places in it stay the same."""
    if not _EXCHANGE.search(text):
        return text
    out = "".join(p if not _EXCHANGE.search(p) else " " * len(p) for p in re.split(r"(\([^()]*\))", text)) if "(" in text else text
    return "".join(p if not _EXCHANGE.search(p) else " " * len(p) for p in re.split(r"([.;])", out))


_COMBINATION = re.compile(r"\bequivalent combination\b|\bcombination of (?:education|training|knowledge)[^.;]{0,60}\bexperience\b", re.I)
_RANGE = re.compile(r"\b\d{1,2} to (\d{1,2}) years\b[^.;]{0,60}\bexperience\b", re.I)
_AT_MOST = re.compile(r"\b(?:a )?(?:maximum(?: of)?|no more than|not more than|at most|up to) (\d{1,2}|" + "|".join(_NUMBER) + r") years?\b[^.;]{0,60}\bexperience\b", re.I)


def most_years(text: str) -> tuple[int, list[str]] | None:
    """The most years a line allows, and the degrees it says it of: "a PhD with no more than 3 years of experience"."""
    m = _AT_MOST.search(text) or _RANGE.search(text)
    if not m or not re.search(r"\byou have\b|\bpost-graduation\b|\bsince graduation\b|\bafter (?:completion|graduation)\b|\bPhD with\b", text, re.I):
        return None
    n = _NUMBER.get(m[1].lower()) or int(m[1])
    return n, [k for k, shape in (("phd", _PHD), ("masters", _MS), ("bachelors", _BS)) if shape.search(text[:m.start()])]


def years_by_degree(text: str) -> dict[str, int]:
    """The years asked for with each degree: "PhD with 5 years, MS with 8" is two different rules. The line is read in the order it
    is written: a number belongs to the degree before it, or, when the line starts with a number, to the one after. "10 years (BS),
    8 years (MS)" says it outright."""
    text = _asks_only(text)
    if _LACKING.search(text):
        return {}   # "without a Bachelor's degree four years": it speaks of the people who have none
    blank = _NOT_DEGREE.sub(lambda m: " " * len(m[0]), text)
    of = lambda words: [level for level, shape in reversed(_SHAPES) if shape.search(words + " ")]  # noqa: E731
    outright: dict[str, int] = {}
    for rule in (_BESIDE, _OR_WITH):
        for m in rule.finditer(blank):
            if _ONE_DEGREE.fullmatch(m[2].strip()):
                outright |= {level: int(m[1]) for level in of(m[2])}
    outright |= {level: 0 for m in _NONE_NEEDED.finditer(blank) for level in of(m[1])}
    if outright:   # said in so many words: "10 years (BS), 8 years (MS)"
        return outright
    for m in _FOR_THOSE.finditer(blank):   # "5 years for candidates with a Master's degree or 3 years for candidates with a PhD"
        outright |= {level: _NUMBER.get(m[1].lower()) or int(m[1]) for level in of(m[2])}
    if len(outright) > 1:
        return outright
    spots = sorted({(m.start(), m.end(), level) for level, shape in _SHAPES for m in shape.finditer(blank)})
    asked = _asked(text, zero=True)
    if not spots or not asked:
        return {}
    if re.search(r"\brespectively\b", text, re.I) and len(spots) == len(asked):
        return {level: n for (_, _, level), (_, n) in zip(spots, asked)}
    marks: list[tuple[int, int, str, Any]] = sorted([(at, end, "degree", level) for at, end, level in spots] + [(at, at, "years", n) for at, n in asked])
    if marks[0][2] == "years" and len(marks) > 1:
        first = next((m for m in marks if m[2] == "degree"), None)
        if first and re.search(r"\bor\b", text[marks[0][0]:first[0]], re.I):   # "2 years in a plant, or an advanced degree": one or the other
            marks = [m for m in marks[1:] if m[0] > first[0] or m[2] == "degree"]
            if not any(m[2] == "years" for m in marks):
                return {}
    if marks[0][2] == "years":
        marks = [(-at, -end, kind, value) for at, end, kind, value in reversed(marks)]
    out: dict[str, int] = {}
    group: list[str] = []
    fresh, last, joined = True, 0, True
    for at, end, kind, value in marks:
        if kind == "degree":
            between = text[last:at] if 0 <= last < at else ""
            joined = bool(re.search(r",|\bor\b", between)) if between else True   # "PharmD/PhD" is one thing, "PhD, or MS" is two
            if group and not fresh and len(between) > 14 and re.search(r"\bor (?:an? )?\W*$", between) and _ORDER[group[-1]] > _ORDER[value]:
                group = []   # "PhD in immunology or a related field, or BS/MS with 6 years": the years are for the second half
            group = [value] if fresh or not group else [*group, value]
            fresh, last = False, end
        else:
            said = text[last:at] if 0 <= last < at else ""
            if re.search(r"\bor (?:at least |an? )?(?:minimum (?:of )?)?$|\bequivalent (?:[\w/-]+ ){0,3}experience \($", said, re.I) and at > 0:
                continue   # "PhD, or 5 years of industry experience": instead of the degree, or of the number before
            # "PhD, or MS with 6 years": the years are the MS's. "PhD or MS in biology with 6 years": they are for both.
            close = abs(at - last) <= 24
            takes = group[-1:] if len(group) > 1 and close and _ORDER[group[0]] > _ORDER[group[-1]] and joined else group
            for level in takes:
                out[level] = max(value, out.get(level, 0))
            fresh, last = True, at + 2
    return out


# A rule about the person's nationality or permission to work, the one that decides most first (science audit 2, N3).
_LIMITS = tuple((kind, re.compile(rule, re.I)) for kind, rule in (
    ("nationality", r"\bnationals? of (?:a|an|one of|the)\b|\bapplications from [^.]{0,160}\bnationals\b|\bapplications from all (?:\w+ )?Member States|\binstitute is located in a CERN"),
    ("clearance", r"(?<!medical )\bsecurity clearance\b|\bITAR\b|\bU\.?S\.? persons?\b|\bsubject to U\.?S\.? export control"),
    ("citizen", r"\b(?:U\.?S\.?|United States) (?:citizen|national)s?(?:hip)?\b|\bpermanent residents?\b(?! \()"),
    ("sponsors", r"\bsponsorship (?:is|may be|will be) available\b|\b(?:will|can|may|able to) (?:consider |offer |provide )?(?:visa )?sponsor(?:ship)?\b(?!.{0,20}\bnot\b)|\bwe (?:do )?sponsor (?:\w+ )?visas?\b"),
    ("sponsorship", r"\bvisas?\b|\bwithout (?:\w+ ){0,5}(?:restrictions?|sponsorship)\b|\bsponsor(?:ship)?\b.{0,60}\b(?:work|employ\w*|visas?|immigration)\b|\bsponsorship (?:will|is|can)\b|\brequire (?:\w+ )?sponsorship\b"),
    ("permission", r"\bauthori[sz](?:ation|ed)t? ?to work\b|\bwork authori[sz]ation\b|\bwork(?:ing)? permit\b|\bright to work\b|\b(?:eligible|permission) to work in\b")))
_REFUSES = re.compile(r"\b(?:unable|not|cannot|no|does not|do not|isn.t)\b.{0,40}\bsponsor|\bsponsorship (?:will|is|can)(?:not| not)\b", re.I)
_NO_LIMIT = re.compile(r"equal (?:employment )?opportunit|regardless of|without regard|discriminat|attention to|\bE-?Verify|immigration support|immigration timelines|clearances? (?:is|are) encouraged|clearance sponsorship|"
                       r"approval and sponsorship|sponsored (?:by|stud|research|retire)|^work authori[sz]ation:?$|^visa sponsorship:?$|\bcompliance requirement\b", re.I)


def limit_in(text: str) -> str:
    """The kind of rule a line sets on nationality or permission to work, or ""."""
    if _NO_LIMIT.search(text) or len(text.split()) < 4:
        return ""
    kind = next((k for k, rule in _LIMITS if rule.search(text)), "")
    return "sponsorship" if kind == "sponsors" and _REFUSES.search(text) else kind


_LEAD = re.compile(r"\b(director|head of|vice president|vp|principal|lead|manager|chief)\b", re.I)
_SENIOR = re.compile(r"\b(senior|sr\.?|staff|scientist (ii|iii|iv|2|3|4)|engineer (ii|iii|iv)|(technician|associate|analyst|specialist|operator|assistant|technologist) (iii|iv|v|3|4|5))\b", re.I)
_INTERN = re.compile(r"\b(intern|internship|co-?op|summer (analyst|student|associate)|studentships?|traineeship|trainee|(technical|doctoral|phd|graduate|master'?s?|undergraduate) students?)\b", re.I)
_POSTDOC = re.compile(r"\bpost-?doc\w*|(?<!predoctoral )(?<!pre-doctoral )\byoung investigators?\b", re.I)   # Ai2 calls its postdocs young investigators
_ENTRY = re.compile(r"\b(pre-?doc\w*|post-?bacc?\w*|research (associate|assistant)|technician|lab (analyst|operator|associate)|associate scientist|new grad\w*|entry[- ]level|junior|lab assistant)\b", re.I)


def read_posting(title: str, rows: list[Line], skip: Collection[str] = (), student_role: bool = False) -> Reading:
    """Everything the page can filter or match on. ``skip`` holds lines a board repeats in most of its postings (the company's
    own description), which say what the company is, not what this job is. Its pay, visa rule and degree are read from every line,
    headings and repeated ones too: employers write them there."""
    every = [(t, "" if s == "head" else s) for t, s in rows]
    headings = {t for t, s in rows if s == "head" and t.endswith(":")}   # "Work Authorization/Security Clearance Requirements:" names a subject and sets no rule
    # some employers write a requirement as a heading: "Bachelor's degree and 4 years of experience, OR:"
    rows = [(t, "required") if s == "head" and len(t) > 25 and _levels(t) and re.search(r"\bOR:?\W*$|\bminimum\b|\brequired\b|\bequivalent\b|\byears\b", t, re.I) or s == "head" and _OR_LINE.match(t) else (t, s) for t, s in rows]
    rows = [r for r in rows if r[1] != "head" and r[0] not in skip]
    student_role = student_role or bool(_INTERN.search(title))
    out = Reading()
    # "PhD in chemistry, physics or biology" says which studies are accepted, not what the job is about
    of_study = lambda t: bool(_levels(t)) or student_role and bool(re.search(r"\bcurrently studying in\b", t, re.I))  # noqa: E731
    degree_lines = [r for r in rows if of_study(r[0])]
    about = term_hits([r for r in rows if not of_study(r[0]) and not (r[1] == "" and _EMPLOYER.search(r[0]))], title)
    accepted = {**{t.key: (r[1] or "mentioned", _quote(r[0]), 1) for r in degree_lines for t in DISCIPLINES if names(t, r[0])}, **term_hits(degree_lines)}
    for r in degree_lines:
        for key in studies_in(r[0]):
            accepted.setdefault(key, (r[1] or "mentioned", _quote(r[0]), 1))
    for key, (strength, quote, _) in accepted.items():
        if key not in BY_KEY or BY_KEY[key].kind == "discipline":
            out.tags.append(Tag("studies", key, strength, quote))
        elif key not in about:
            about[key] = (strength, quote, 1)
    for key, (strength, quote, n) in about.items():
        kind = "discipline" if BY_KEY[key].kind == "discipline" else "skill"
        # one passing mention of a field in the body is not what the posting is about
        out.times[key] = n
        if kind == "skill" or strength in ("title", "required") or n >= 2:
            out.tags.append(Tag(kind, key, strength, quote))
    *degree, out.takes_md = _degree(rows, student_role)
    if not degree[0]:
        *degree, out.takes_md = _degree(every, student_role)
    out.degree = tuple(degree)
    out.doctors = tuple(dict.fromkeys(k for t, st in rows if st != "preferred" and "md" in _levels(_needed(t)) for k in doctor_kinds(_no_dynamics(_needed(t)))))
    refused = next(((who, _quote(t)) for t, _ in every if (who := shut_out(t))), None)
    out.shut_out = refused
    if not out.degree[0]:   # "Preferred: a PhD in genetics": worth knowing, and no bar
        wish = next(((min(got, key=DEGREE_ORDER.index), _quote(t)) for t, st in rows if st == "preferred" and (got := _levels(t) & set(DEGREE_ORDER))), None)
        out.degree_wish = wish
    pays = pays_in(every)
    out.pay, out.pay_lines = pay_in(every), tuple(dict.fromkeys(p[4] for p in pays)) if len(pays) > 1 else ()
    careers: dict[str, str] = {}
    if student_role:
        student = next((t for t, _ in rows if _ENROLLED.search(t) and _levels(t) and not _REFUSED.search(t)), "")
        levels = _levels(student)
        if not student and refused and "phd_student" in refused[0]:   # "PhD students are not eligible": for those who are studying below that
            student, levels = next((t for t, _ in rows if _STUDYING.search(t)), ""), {"bachelors", "masters"}
            levels = levels if student else set()
        levels = levels & {"bachelors", "masters", "phd"}
        if student and levels:
            only = re.search(r"\((?:ph\.?d|phd only|masters?|m\.?s\.?|b\.?s\.?)\)|\bph\.?d only\b", title, re.I)   # "Epidemiology Intern (PhD)"
            levels = levels & (_levels(only[0]) or levels) or levels if only else levels
            out.studying = (tuple(k for k in ("bachelors", "masters", "phd") if k in levels), _quote(student))
        if "bachelors" in levels:
            careers["undergraduate"] = _quote(student)
        if levels & {"masters", "phd"}:
            careers["graduate"] = _quote(student)
    elif _POSTDOC.search(title):
        careers["postdoctoral"] = title
    elif _LEAD.search(title):
        careers["lead"] = title
    elif _SENIOR.search(title):
        careers["experienced"] = title
    elif _ENTRY.search(title):
        careers["entry"] = title
    # each degree's own number, from every line that asks for one; the lowest when the posting has several rungs ("Director: 10, Senior: 14")
    each: dict[str, int] = {}
    each_line: dict[str, str] = {}
    for text, strength in rows:
        if strength == "preferred" or _REFUSED.search(text) or _PEOPLE.search(text):
            continue
        if _TERM.search(text):
            continue
        for level, n in years_by_degree(_needed_years(text)).items():
            if level not in each or n < each[level]:
                each[level], each_line[level] = n, _quote(text)
    out.by_degree, out.year_lines = each, tuple(dict.fromkeys(each_line.values()))
    for text, _ in rows:
        cap = most_years(text)
        if cap and len(cap[1]) == 1 and cap[1][0] in ("phd", "masters"):
            out.most_by[cap[1][0]] = cap[0]
            out.by_degree.setdefault(cap[1][0], 0)
            out.year_lines = tuple(dict.fromkeys((*out.year_lines, _quote(text))))
        elif cap and out.at_most is None:
            out.at_most = (cap[0], _quote(text))
    if each.get(out.degree[0]):
        out.years = (each[out.degree[0]], each_line[out.degree[0]])   # what the lowest degree it accepts is asked for
    ladder: list[tuple[int, str]] = []   # "3 years for a Senior MSL", "0-2 years for an MSL": rungs of one posting, and the lowest is what it asks
    skip_next = False
    for text, strength in rows if not out.years else ():
        alone, skip_next = skip_next, bool(re.search(r"\bor\W*$", text, re.I))   # "a degree, or" and on the next line "2 years": instead of the degree
        plain = _asks_only(text)
        asked = _asked(plain, zero=True)
        kind = re.search(r"experience|industry|postdoc", plain, re.I) or strength == "required" and re.search(r"\byears?,? (?:in|of|as|building|working|developing|designing|doing|leading|managing|with|supporting|conducting)\b", plain, re.I)
        # a term of employment or the time since a degree is no experience asked for ("within one year of completing their PhD")
        if not asked or strength == "preferred" or not kind or alone or _LACKING.search(plain) or _TERM.search(plain):
            continue
        first = re.search(rf"\b(?:{asked[0][1]}|{next((w for w, n in _NUMBER.items() if n == asked[0][1]), 'none')})\b", plain, re.I)
        if plain.count(")") > plain.count("("):
            continue   # the end of a bracket that opened on the line before
        if first and re.search(r"\bor (?:at least |an? )?(?:minimum (?:of )?)?$|\bequivalent (?:[\w/-]+ ){0,3}experience \($", plain[:first.start()], re.I) and _levels(plain[:first.start()]):
            continue   # "PhD, or 5 years of equivalent experience": instead of the degree
        if first and (re.search(r"\bprefer|\bideally\b", plain[:first.start()], re.I) or re.search(r"^[^,;.]{0,60}\bpreferred\b", plain[first.start():], re.I)):
            continue   # "preferably within diagnostics", after the number, takes nothing away
        if years_by_degree(text) and not _OR_WITH.search(text):
            continue
        n = asked[0][1]
        if re.search(r"\bfor an? (?:senior |sr\.? |principal |lead )?[A-Z]", plain):
            ladder.append((n, _quote(text)))
        elif n and (out.years is None or n > out.years[0]):   # the most across lines: all of them are asked for
            out.years = (n, _quote(text))
    if len(ladder) > 1:
        out.years = min(ladder) if min(ladder)[0] else out.years
    elif ladder and ladder[0][0] and (out.years is None or ladder[0][0] > out.years[0]):
        out.years = ladder[0]
    if out.years is None and any(each.values()) and not any(k in each for k in (out.degree[0],)):
        level = min((k for k in each if each[k]), key=_ORDER.get)
        out.years = (each[level], each_line[level])
    if "entry" in careers and out.years and out.years[0] >= 4:
        careers.pop("entry")   # an "associate" who needs five years is not starting out
    out.tags += [Tag("career", c, "required", q) for c, q in careers.items()]
    found = {q: kind for text, _ in every if text not in headings and (kind := limit_in(text)) for q in (_quote(text),)}
    kinds = [k for k, _ in _LIMITS]
    out.limits = sorted(((kind, q) for q, kind in found.items()), key=lambda x: kinds.index(x[0]))[:3]
    return out


# Postings that are not an opening: a list to join, or an invitation to suggest a job.
_NOT_AN_OPENING = re.compile(r"\b(talent (community|network|pool|pipeline)|general (application|interest)|open application|future (\w+ ){0,4}(roles?|openings?|opportunit\w*|positions?)|"
                             r"(register|express\w*) (your |of )?interest|pitch us|speculative|join our network|don.t see)\b", re.I)
_NOT_SCIENCE = re.compile(r"\b(account(ant|ing| supervisor| executive| manager| management| director)|sales|recruit\w*|talent|finance|financial|legal|counsel|paralegal|attorney|marketing|"
                          r"human resources|people (partner|operations)|payroll|procurement|supply chain|buyer|facilities|office (manager|coordinator)|executive assistant|"
                          r"administrative|receptionist|communications|public relations|customer|business (development|partner|operations|analyst)|commercial|gtm|go-to-market|"
                          r"thought leader|shipping|courier|driver|custodian|janitor\w*|maintenance|hvac|electrician|reimbursement|billing|tax|treasury|investor|events?|brand|warehouse|logistics|chief of staff|compliance|audit\w*|"
                          r"publications?|advertising|promotion|category management|market (access|insights?)|pricing|payer|portfolio insights|m&a|product manag\w*|ecosystem|developer relations|ehs|clinical labels|writer|relationship manager|vendor|geopolitical|crisis|records?|payments?|materials management|packaging operator|hazardous|"
                          r"(immunology|oncology|neuroscience|sales|field) training|capability|ai strategy|contracts? (manager|management|specialist|administrator|associate|negotiat\w*)|partnerships?|policy|chef|cook|revenue|collections|"
                          r"(information |cyber|product |network |red team )?security|infosec|identity|network engineer|help desk|desktop|salesforce|erp|sap|it (support|manager|engineer|operations))\b", re.I)
_SCIENCE = re.compile(r"\b(scientist\w*|scientific|research\w*|bioinformat\w*|cheminformat\w*|\w*biolog\w*|\w*chemis\w*|chemical synthesis|computational|\w*statistic\w*|post-?doc\w*|laborator\w*|lab|"
                      r"\w*genom\w*|proteom\w*|clinical (research|trials?|data|scien\w*|development|lab\w*)|pharmac(olog|okinet|ometric|euti)\w*|toxicolog\w*|\w*assays?|proteins?|molecular|"
                      r"immuno\w*|\w*neuro\w*|(in )?vivo|vivarium|\w*patholog\w*|histolog\w*|crystallograph\w*|spectroscop\w*|\w*microscop\w*|cytometry|physic(s|ist)\w*|mathematic\w*|bioprocess|fellow|"
                      r"principal investigator|medical (director|monitor|scien\w+ liaison)|\bMSL|sequencing|drug discovery|drug (?:product|substance)|mRNA|\w*process development|formulation|ADME|bioanalytical|PBPK|pharmacometric\w*|"
                      r"histotech\w*|genetic counselor|clinical imaging|translational sciences?|study director|technical studentships?|nonclinical|preclinical|metrolog\w*|(?:doctoral|summer|phd) students?(?: programme)?|(?:intern\w*|co-?op) \(ph\.?d\)|material\w* analysis|cell culture|tissue culture|translational medicine|data scien\w*|"
                      r"quality control (analyst|associate)|qc (analyst|associate)|crispr|epidemiolog\w*)\b", re.I)
_TECHNICAL = re.compile(r"\b(engineer\w*|developer|machine learning|ml|ai|data analyst|technician|automation|robotic\w*|algorithm\w*|software|member of technical staff|interns?|internship|"
                        r"co-?op|apprentice\w*|returnship|analyst|operator|drug design|machinist|informatics|studentships?|trainee\w*)\b", re.I)
_OTHER_TEAM = re.compile(r"\b(sales|business development|bd|finance|legal|people|human resources|marketing|commercial\w*|corporate development)\b", re.I)


# "Research Scientist, Open Ecosystem": the role comes first and the team after it, and a team's name says nothing about the role.
_RESEARCH_ROLE = re.compile(r"\b(scientists?|(?:computational|molecular|cell|structural|translational|systems) (?:biology|sciences?|chemistry|medicine)|studentships?|study director|in[- ]vivo|research (intern\w*|engineer|associate|assistant|fellow|specialist|technician)|investigators?|pre-?doc\w*|post-?(doc|bacc?)\w*|biologist|chemist|physicist|statistician|biostatistician)\b", re.I)


def role_kind(title: str, department: str = "") -> str:
    """"science" when the title itself says so; "technical" for engineering, software and unnamed internships, which are kept
    only when the posting's own words are about a field of science; "" for everything else, and for what is not an opening."""
    role, whole = re.split(r"[,(\u2013\u2014]|\s-\s", title)[0], re.split(r"[(\u2013\u2014]|\s-\s", title)[0]   # before the team, and with what follows a comma
    if re.search(r"\bproduct designer|\bdesigner\b", role, re.I):
        return ""
    if any(_RESEARCH_ROLE.search(r) and not _NOT_SCIENCE.search(r) for r in (role, whole)) and not _NOT_AN_OPENING.search(title):
        return "science"
    if _NOT_AN_OPENING.search(title) or _NOT_SCIENCE.search(title):
        return ""
    if re.search(r"\bscientists?\b|\bresearch (associate|assistant|fellow)", title, re.I):
        return "science"
    if _OTHER_TEAM.search(department or "") and not re.search(r"\blab(?:oratory)? (?:associate|assistant|technician|analyst)", title, re.I):   # a bench job inside a sales team is still one
        return ""
    return "science" if _SCIENCE.search(title) else "technical" if _TECHNICAL.search(title) else ""


# Software and IT, and building or moving things: at a research employer the work itself is often no science.
_SERVICE = re.compile(r"\b(software|develop(?:er|ment)s?\b(?=.*\b(?:python|java|full)\b)|full[- ]stack|backend|frontend|devops|cloud|platform|infrastructure|site reliability|data (?:cent(?:er|re)|engineer\w*|governance)|enterprise|contact cent(?:er|re)|solutions?|deployed|"
                      r"construction|asset management|cmms|project engineer\w*|equipment|packaging|field (?:service|engineer)|detection|response|it|business|operations|resilience|community|assurance|quality|supplier|program manager|manufactur\w*|service|production|support|architect|designer|design & construction)\b", re.I)
_ABOUT_TITLE = re.compile(r"\b(BCI|imaging|simulat\w*|optics|scientific|robotic\w*|robot|implant|surgery|clinical|trial|hippocampus|neur\w+|bio\w+|chem\w+|gen(?:e|etic|omic)s?|drug|agentic discovery|virtual cell)\b", re.I)
# Words a company uses of itself ("our drug discovery platform"): for a service role they count only in the title, or with a science degree or method.
_BROAD = frozenset("pharmacology biotechnology clinical_research biomedical_engineering materials_science machine_learning social_science mechanical_engineering cancer physiology electrical_engineering robotics".split())
_BENCH = re.compile(r"\b(technicians?|analysts?|students?|studentships?|interns?|internship|co-?op|apprentice\w*|operator)\b", re.I)
_OFFICE_STUDIES = frozenset("computer_science engineering any_science data_science business economics plain_statistics statistics general_mathematics mathematics machine_learning mechanical_engineering electrical_engineering".split())
_LAB_SUBJECTS = frozenset("biology chemistry biochemistry microbiology molecular_biology physics physical_science life_science materials_science environmental_science food_science".split())


_NEVER_SCIENCE = re.compile(r"\b(?:data governance|product support|customer support|packaging|supplier)\b", re.I)


def about_science(read: Reading, title: str = "") -> bool:
    """Whether a technical posting is about a field of science, not only about software. A service role needs the field in its title or among
    what it asks for; one passing word is not enough (science audit 2, N17). Work at a bench is known by its methods or its studies too."""
    fields = [t for t in read.tags if t.facet == "discipline" and t.value != "computer_science"]
    if _NEVER_SCIENCE.search(title) and not any(t.strength == "title" for t in fields):
        return False
    if _SERVICE.search(title) and not (fields and _ABOUT_TITLE.search(title)):
        taught = any(t.facet == "studies" and t.value not in _OFFICE_STUDIES for t in read.tags) or any(t.facet == "skill" and BY_KEY[t.value].kind == "lab" and t.value != "gmp" for t in read.tags)
        return any(t.strength == "title" or (t.value not in _BROAD or taught) and t.value != "machine_learning" and (t.strength in ("required", "preferred") or read.times.get(t.value, 0) > 1) for t in fields)
    if fields:
        return True
    methods = [t for t in read.tags if t.facet == "skill" and BY_KEY[t.value].kind == "lab" and t.value != "gmp"]
    if re.search(r"\b(?:R&D|research|animal|vivarium) technicians?\b", title, re.I) and methods:
        return True
    return bool(_BENCH.search(title)) and (len(methods) > 1 or any(t.facet == "studies" and t.value in _LAB_SUBJECTS for t in read.tags))


def for_a_student(title: str, rows: Iterable[Line]) -> bool:
    """Whether the title or the text says it is an internship, a traineeship or a post for someone who is studying."""
    return any(_INTERN.search(t) or _ENROLLED.search(t) for t in (title, *(t for t, _ in rows)))


def job_type(title: str) -> str:
    if re.search(r"\bfellowships?\b", title, re.I) and not _INTERN.search(title):
        return "postdoc" if _POSTDOC.search(title) else "fellowship"   # an employer's own fellowship is one, and is found as one
    return "internship" if _INTERN.search(title) else "postdoc" if _POSTDOC.search(title) else "research_position"


_STATE_NAME = re.compile(r"\b(" + "|".join(sorted((re.escape(n) for n in STATES.values()), key=len, reverse=True)) + r")\b")
_STATE_CODE = re.compile(r"(?:,\s*|^)(" + "|".join(STATES) + r")\b")
_BY_NAME = {name: code for code, name in STATES.items()}
# US cities whose name alone says the state. "Cambridge", "Durham" and "Portland" are left out: each is also somewhere else.
_CITY = {city: code for code, cities in {
    "CA": "South San Francisco|San Francisco|San Diego|Los Angeles|San Jose|Palo Alto|Mountain View|Berkeley|Oakland|Emeryville|Redwood City|San Carlos|Foster City|Fremont|"
          "Pleasanton|Fresno|Irvine|La Jolla|Menlo Park|Burlingame|Sacramento|Santa Barbara|Alameda|Hayward", "MA": "Boston|Somerville|Watertown|Waltham|Woburn",
    "NY": "New York City|NYC|Brooklyn|Long Island", "WA": "Seattle|Bothell", "UT": "Salt Lake City", "TX": "Austin|Houston|Dallas|San Antonio", "IL": "Chicago",
    "PA": "Philadelphia|Pittsburgh", "MD": "Baltimore|Rockville|Gaithersburg|Bethesda", "CO": "Denver|Boulder", "NC": "Research Triangle Park|Raleigh|Chapel Hill", "GA": "Atlanta",
    "NJ": "Princeton|Jersey City", "MN": "Minneapolis", "AZ": "Phoenix|Tucson"}.items() for city in cities.split("|")}
_US_CITY = re.compile(r"\b(" + "|".join(sorted(map(re.escape, _CITY), key=len, reverse=True)) + r")\b")
_ABROAD = re.compile(r"\b(United Kingdom|UK|England|Scotland|Wales|London|Oxford|Milton Park|Canada|Ontario|Toronto|Montr[eé]al|Vancouver|Quebec|British Columbia|India|Hyderabad|Bangalore|Bengaluru|"
                     r"Japan|Tokyo|Germany|Berlin|Munich|Heidelberg|Darmstadt|France|Paris|Switzerland|Z[uü]rich|Lausanne|Basel|Geneva|Netherlands|Amsterdam|Leiden|Utrecht|Belgium|Denmark|"
                     r"Copenhagen|Sweden|Stockholm|Norway|Finland|Spain|Barcelona|Madrid|Portugal|Lisbon|Italy|Milan|Austria|Vienna|Poland|Warsaw|Ireland|Dublin|Israel|Tel Aviv|Singapore|China|"
                     r"Shanghai|Beijing|Hong Kong|Taiwan|South Korea|Seoul|Australia|Sydney|Melbourne|Brazil|Mexico City|Costa Rica|Europe|EMEA|Hungary|Budapest|Czechia|Romania|Turkey|Philippines)\b")


_ENGLISH = frozenset("the and of to in with for a is on you we our will be as or are your this that at by from".split())
_SCRIPT = re.compile(r"[\u0370-\u1fff\u3040-\u9fff\uac00-\ud7af]")   # Greek and Cyrillic up to Thai, and East Asian


def not_english(text: str) -> bool:
    """Whether a posting is written in another language: a page in English must say so before a person opens it."""
    letters = re.findall(r"[^\W\d_]", text[:4000])
    if len(letters) > 40 and len(_SCRIPT.findall(text[:4000])) > 0.3 * len(letters):
        return True
    words = re.findall(r"[^\W\d_]+", text[:4000].lower())
    return len(words) >= 25 and sum(w in _ENGLISH for w in words) < 0.07 * len(words)


def states_in(place: str) -> set[str]:
    """US states a stated place is in, and "intl" for a place outside the US. A place that could be two places gives neither."""
    found: set[str] = set()
    for part in str(place or "").split(";"):
        part = part.strip()
        if _SCRIPT.search(part) or _ABROAD.search(part) and not re.search(r"\b(United States|USA?)\b", part) and not _US_CITY.search(part):
            found.add("intl")   # "Toronto, Ontario, CA" is Canada, not California
            continue
        codes = set(_STATE_CODE.findall(part))
        names = {_BY_NAME[n] for n in _STATE_NAME.findall(part)}
        # "New York, NY" and "Washington, DC": the code says it best
        found |= codes or names or {_CITY[c] for c in _US_CITY.findall(part)}
    return found


_CLOSES = re.compile(r"\b(closing date|application deadline|deadline for applications?|deadline to apply|applications? (?:will )?(?:close[sd]?|are due|due)|apply (?:by|before|no later than)|"
                     r"applications? (?:must be |should be )?(?:received|submitted) (?:by|before|no later than))\b", re.I)
_MONTH = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_DAY = re.compile(r"(?P<iso>20\d\d-\d\d-\d\d)|(?P<d1>\d{1,2})(?:st|nd|rd|th)?\s+(?P<m1>[A-Z][a-z]{2,8})\.?,?\s+(?P<y1>20\d\d)|(?P<m2>[A-Z][a-z]{2,8})\.?\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y2>20\d\d)|"
                  r"(?P<d3>\d{1,2})\.(?P<m3>\d{1,2})\.(?P<y3>20\d\d)|(?P<s1>\d{1,2})/(?P<s2>\d{1,2})/(?P<y4>20\d\d|\d\d)\b")


def _one_day(m: re.Match[str]) -> date | None:
    """The day a date names, or None when it could be two: 5/6 is the fifth of June or the sixth of May."""
    if m["iso"]:
        return date.fromisoformat(m["iso"])
    if m["d3"]:
        return date(int(m["y3"]), int(m["m3"]), int(m["d3"]))
    if m["s1"]:
        a, b, year = int(m["s1"]), int(m["s2"]), int(m["y4"]) % 100 + 2000
        return date(year, b, a) if a > 12 or a == b else date(year, a, b) if b > 12 else None
    return date(int(m["y1"] or m["y2"]), _MONTH[(m["m1"] or m["m2"])[:3].lower()], int(m["d1"] or m["d2"]))


_MONTH_DAY = re.compile(r"\b((?:January|February|March|April|May|June|July|August|September|October|November|December)) (\d{1,2})\b(?!,? 20)")


def days_in(text: str) -> list[str]:
    """Every date a sentence names that can only be one day."""
    out = []
    for m in _DAY.finditer(text):
        try:
            day = _one_day(m)
        except (ValueError, KeyError):
            continue
        out += [day.isoformat()] if day else []
    return out


def closing_in(rows: Iterable[Line], today: str) -> tuple[str, str]:
    """(closing day, its sentence). The day is "" when it can be read two ways or is already past, and the sentence is still given, so
    the page never says that no date is stated. Both are "" when the posting gives none."""
    unread = ""
    for text, _ in rows:
        said = _CLOSES.search(text)
        first = _MONTH_DAY.search(text) if said else None
        if first and first.end() <= said.start() and not _DAY.search(text):   # "January 3 at 11:59 PM PST, Application Deadline": the next such day
            try:
                day = date(int(today[:4]), _MONTH[first[1][:3].lower()], int(first[2]))
            except (ValueError, KeyError):
                continue
            return (day if day.isoformat() >= today else day.replace(year=day.year + 1)).isoformat(), _quote(text)
        m = _DAY.search(text, said.end()) if said else None
        if not m or m.start() - said.end() > 60:
            continue
        try:
            day = _one_day(m)
        except (ValueError, KeyError):
            continue
        if day and today <= day.isoformat() <= f"{int(today[:4]) + 3}-12-31":
            return day.isoformat(), _quote(text)
        unread = unread or _quote(text)
    return "", unread


def unescape(raw: str) -> str:
    return html_text.unescape(raw or "")
