"""What degree a person has or is working on, read from their résumé (2026-12-23, science audit 1, finding C3).

Being wrong here is worse than being silent: a student read as a graduate is shown the wrong jobs. So a degree counts as finished only
with a date that has passed, as current only with a date still to come or a word that says so, and one with no date at all is left for
the person to answer. Two capital letters are a degree only where they can be one: "MS in Chemistry", never "LC-MS" or "Boston, MA"."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from gambit.opportunities.taxonomy import DISCIPLINES, STUDIES, pattern

RANK = {"none": 0, "associate": 1, "bachelors": 2, "masters": 3, "phd": 4, "md": 4}


@dataclass(frozen=True)
class Held:
    """One degree with its own subject: a doctorate begun in neuroscience says nothing of what a Bachelor's was in."""
    degree: str
    subject: str = ""                   # in the person's words, "" when the line does not say it for sure
    done: bool = True                   # False: being studied now
    fields: tuple[str, ...] = ()        # the subject as fields of the registry
    kind: str = ""                      # which professional doctorate: physician | pharmacist | veterinarian | dentist


@dataclass(frozen=True)
class Level:
    degree: str = ""                    # highest finished: none | associate | bachelors | masters | phd | md; "" when not known
    student: str = ""                   # undergraduate | graduate, when studying now
    quote: str = ""                     # the line it rests on
    sure: bool = True                   # False: a degree was found but nothing says whether it is finished
    subject: str = ""                   # of the degree above, or of the one being studied when none is finished
    fields: tuple[str, ...] = ()
    held: tuple[Held, ...] = ()         # every degree found, highest first


_BLANK = re.compile(r"\b(?:LC|GC|ICP|MALDI|HR|HPLC|UPLC|IM|ESI|Q-?TOF|TOF)[-/ ]?MS(?:[-/]MS)?\b|\bMS[-/]MS\b|\bMS (?:Office|Excel|Word|Teams|Project|Access|PowerPoint)\b|\bmaster(?:ed|ing)\b", re.I)
# a two letter state after a town, or before a ZIP code: "Boston, MA", "Baltimore, MD 21201"
_STATE = re.compile(r"(?<=[a-z]), ?(?:MA|MD|MS|AA|AS)\b(?=\s*(?:$|\d{5}|[|,;)•·–-]))")
_TOWNS = ("Baltimore|Bethesda|Rockville|Towson|Gaithersburg|Germantown|Silver Spring|College Park|Frederick|Annapolis|Columbia|Laurel|Hyattsville|Potomac|Salisbury|Hagerstown|Bowie|Boston|Cambridge|Worcester|Springfield|Lowell|Somerville|Waltham|Medford|Newton|"
          "Quincy|Amherst|Woburn|Burlington|Lexington|Andover|Salem|Brookline|Framingham|Watertown|Jackson|Oxford|Starkville|Hattiesburg|Biloxi|Gulfport|Tupelo|Pago Pago")
# "Rockville MD 20850", "Towson MD, 2019": a state, and never a doctor or a Master's (re-test 2, finding 5)
_TOWN_STATE = re.compile(rf"(?i:\b(?:{_TOWNS})),? (?:MD|MA|MS|AS|Ma|Md|Ms)\b(?!\s+(?:in|degree)\b)|(?<=[a-z]) (?:MD|MA|MS|AS)(?= \d{{5}}\b)")
_WORDS = (
    ("phd", r"Ph\.?\s?D\.?s?\b|D\.?\s?Phil\b|Doctor of Philosophy|doctora(?:te|l degree)|[Dd]octorate\b|doctoral (?:candidate|student)|\bSc\.?D\b|\bEd\.?D\b|\bDr\.?\s?P\.?H\b|\bDr\.? ?(?:rer\.? ?nat|phil|-?Ing)\b\.?|\bDoctorado\b|\bDoctorat\b|\bDoutorado\b|\bDottorato\b|\bPromotion(?=,| zum\b)|Doctor of (?:Science|Engineering|Education|Public Health|Business Administration)"),
    ("md", r"Doctor of (?:Medicine|Osteopathic Medicine|Veterinary Medicine|Pharmacy|Dental)|\bM\.D\.|\bD\.?V\.?M\b|\bPharm\.?\s?D\b|\bMBBS\b|\bM\.B\.B\.S|\bMB,? ?B?ChB?\b|\bMBBCh\b|\bMB ?BChir\b|\bM\.B\.,? ?B\.(?:S|Ch)\b\.?|\bMedical Doctor\b|\bDr\.? ?med\b\.?|\bM[eé]dico[ -]Cirujano\b|\bD\.O\.(?=\W)|\bD\.?D\.?S\b|\bD\.?M\.?D\b|\bB\.?D\.?S\b|\bB\.?V\.?Sc\b|\bPsy\.?D\b|\bO\.D\.|\bDPT\b|\bDNP\b|\bAu\.?D\b|Doctor of (?:Psychology|Optometry|Physical Therapy|Nursing Practice|Audiology)"),
    ("masters", r"\bMaster(?:['’]?s)? (?:of|in|degree|program|student)|\bMaster['’]?s\b|\bM\.\s?S\.?\s?c?\b\.?|\bM\.?Sc\b|\bM\.\s?A\.|\bMBA\b|\bM\.B\.A|\bMPH\b|\bM\.P\.H|\bM\.?Eng\b|\bM\.?Phil\b|\bM\.?Ed\b|\bMSE\b|\bMSN\b|\bM\.?\s?Tech\b|\bM\.?Res\b|\bMPP\b|\bMPA\b|\bS\.M\.(?=\W)|\bMBiotech\b|\bMChem\b|\bMSci\b|\bMPhys\b|\bMBiol\b|\bSc\.?M\b|\bMHS\b|\bMHA\b|\bMCR\b"),
    ("bachelors", r"\bBachelor|\bB\.\s?S\.?\s?c?\b\.?|\bB\.?Sc\b|\bB\.\s?A\.|\bA\.B\.|\bBBA\b|\bB\.B\.A|\bB\.?Eng\b|\bB\.?Tech\b|\bBSE\b|\bBFA\b|\bBSN\b|\bSc\.?\s?B\b|\bS\.B\.(?=\W)|\bBBiotech\b|\bLicen[cz]iatura\b|\bLicenciado\b|\bLicence (?=(?:in|en|de)\b)|\bB\.?Pharm\b|\bB\.E\.(?=\W)|\bBASc\b|\bBHSc\b|\bBMLS\b|\b[Uu]ndergraduate (?:degree|student)"),
    ("associate", r"\bAssociate(?:['’]?s)? (?:[Dd]egree|(?:of|in) (?:Science|Arts|Applied))|\bAssoc\.? (?:of|in) (?:Science|Arts|Applied)|\bADN\b|\bAssociate['’]s\b|\bA\.A\.S?\b|\bAAS\b|\bA\.S\.(?=\W)"),
)
_LEVELS = tuple((level, re.compile(rule, re.I if level in ("md",) else 0)) for level, rule in _WORDS)
_SHORT = {"MD": "md", "DO": "md", "MS": "masters", "MA": "masters", "BS": "bachelors", "BA": "bachelors", "AB": "bachelors", "AA": "associate", "AS": "associate"}
_SHORT_USE = re.compile(r"(?<![\w-])(MD|DO|MS|MA|BS|BA|AB|AA|AS)(?=\s+in\s+[A-Z]|\s+degree|\s*[,()/:|–—-]|\s+[A-Z][a-z]+(?:\s+[A-Z&][\w&]*)*\s*(?:,|\(|\||$|–|—|-)|\s*$|/(?:MD|MS|MA|BS|BA|Ph)|\s+[A-Z][a-z]+(?:\s+(?:(?:and|of|in)\s+)?[A-Z&][\w&]*)*\s+['’(]?\d|\s+['’(]?(?:19|20)\d\d)")
_SCHOOL = re.compile(r"\b(universit|college|institut|school|academy|polytechnic|\bU\.? of\b|\bUC\b|\bCSU\b|\bMIT\b|state\b)", re.I)
_GOING = re.compile(r"\b(expected|anticipated|expecting|candidate|in progress|present|current(?:ly)?|ongoing|pursuing|enrolled|incoming|rising (?:sophomore|junior|senior)|sophomore|freshman|(?:college|university) (?:junior|senior)|"
                    r"(?:junior|senior) (?:year|standing|undergraduate)|third[- ]year|second[- ]year|first[- ]year|fourth[- ]year|ABD)\b|\bstudent\b", re.I)
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)} | {"spring": 5, "summer": 8, "fall": 12, "winter": 2}
_WHEN = re.compile(r"(?:\b(?P<m>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|spring|summer|fall|winter)[a-z]*\.?,?\s+)?(?:(?P<n>0?[1-9]|1[0-2])/)?(?P<y>(?:19|20)\d\d)\b|\b(?P<n2>0?[1-9]|1[0-2])/(?P<y2>\d\d)\b|(?<!\d)['’](?P<y3>\d\d)\b", re.I)
_DELIM = r"(?=\s*(?:,|;|\(|\||\.\s|\.$|–|—| - |$|•|·|\b(?:minor|with|at|from|and minor|expected|class of|gpa|summa|magna|cum)\b|\d))"
_IN = re.compile(rf"\b(?:in|major(?:ing)?(?: in)?:?|majors?:|concentration:)\s+(?P<s>[A-Z][A-Za-z&/' -]{{2,70}}?){_DELIM}", re.I)
_OF = re.compile(rf"\b(?:Master|Bachelor|Doctor|Associate)s? of (?P<s>(?!Science|Arts|Applied|Philosophy|Medicine|Osteo|Veterinary|Dental|Fine)[A-Z][A-Za-z&/' -]{{2,60}}?){_DELIM}")
_NO_SUBJECT = re.compile(r"\b(licen[sc]ed?|registered|certified|board|universit|college|institut|school|academy|polytechnic|hospital|faculty of|department|campus|honou?rs?\b|hons\b|cum laude|distinction|candidate|student|expected|present|degree|^(?:sciences?|arts|arts and sciences)$|dean|scholar|thesis|"
                         r"dissertation|advis[oe]r|program\b|state\b|the\b)", re.I)
# a word that belongs in the name of a subject: a line that does not say "in" needs one, so a town or a name is never taken for one
# The parts of a résumé. A heading is never a subject, and with an education section only that section, and the person's own header, count.
_HEADING = re.compile(r"^\W*(?:(education(?:al)?(?: (?:and|&) (?:training|certifications?|honou?rs|awards))?(?: background| history)?|academic (?:background|history|record|qualifications)|qualifications|degrees|credentials|(?:formal )?training|school(?:ing)?)|"
                      r"(?:professional |work |research |relevant |teaching |clinical |industry |selected |technical |other )*(?:experience|history|employment|skills?|research|publications?|awards?|honou?rs|teaching|references?|projects?|certifications?|interests?|summary|profile|contact|"
                      r"presentations?|leadership|activities|service|positions?|appointments?|languages?|tools|methods|coursework|objective|background|affiliations|memberships?|volunteer(?:ing)?|about me|grants?|fellowships?))\W*$", re.I)
# Somebody else's degree: a supervisor, an adviser, a reference. Laboratory résumés name them as a rule (science audit 3, R1).
_OTHERS = re.compile(r"\b(?i:principal investigators?|P\.?I\.?|co-?PI|(?:co-?)?advis[eo]rs?|(?:co-?)?mentors?|supervisors?|supervised by|report(?:ed|ing|s)? (?:directly )?to|references?|(?:laborator(?:y|ies)|labs?|group) of|under|with|assist(?:ed|ing)|for|committee|collaborat\w+|manager|director|chair)\b\s*[:,-]?\s*"
                     r"(?:Drs?\.?\s+|Prof(?:essor)?\.?\s+)?(?:[A-Z][\w.'’-]*[ ,]+){1,4}(?:(?:M\.?D\.?|D\.?V\.?M\.?|Pharm\.?D\.?|Ph\.?\s?D\.?|D\.?Phil|M\.?P\.?H\.?|M\.?S\.?|D\.?O\.?)(?:[,/ &]+|\b|$))+")
_NAMED = re.compile(r"^\W*(?:Drs?\.?\s+|Prof(?:essor)?\.?\s+)?((?:[A-Z][\w'’.-]*\s+){1,3}[A-Z][\w'’-]+)\s*,\s*(?:(?:M\.?D\.?|D\.?V\.?M\.?|Pharm\.?D\.?|Ph\.?\s?D\.?|D\.?Phil|M\.?P\.?H\.?|M\.?S\.?|D\.?O\.?)(?:[,/ &]+|\b|$))+")
_TOP_NAME = re.compile(r"^\W*(?:Drs?\.?\s+|Prof(?:essor)?\.?\s+)?(?:[A-Z][\w'’.-]*\s+){1,4}?[A-Z][\w'’-]*[\s,]+\(?(?:[A-Z][A-Za-z.]{0,7}\b\.?[\s,/&()-]*)+$")
_LEFT = re.compile(r"\b(?:not held|left (?:without|before|early|after|for)|withdrew|withdrawn|not (?:awarded|completed|finished|conferred)|incomplete|did not (?:finish|complete|graduate)|left (?:the )?program|discontinued|no degree|unfinished)\b", re.I)
_KINDS = (("veterinarian", r"\bB\.?V\.?Sc\b|\bD\.?V\.?M\b|\bV\.?M\.?D\b|Doctor of Veterinary"), ("pharmacist", r"\bPharm\.?[\s-]?D\b|Doctor of Pharmacy"), ("dentist", r"\bB\.?D\.?S\b|\bD\.?D\.?S\b|\bD\.?M\.?D\b|Doctor of Dental"), ("other", r"\bPsy\.?D\b|\bO\.D\.|\bDPT\b|\bDNP\b|\bAu\.?D\b|Doctor of (?:Psychology|Optometry|Physical Therapy|Nursing Practice|Audiology)"),
          ("physician", r"\bM\.?D\.?(?=\W|$)|\bD\.O\.|\bDO\b|\bMBBS\b|\bM\.B\.B\.S|\bMB,? ?B?ChB?\b|\bMBBCh\b|\bMB ?BChir\b|\bM\.B\.,? ?B\.(?:S|Ch)\b\.?|\bMedical Doctor\b|\bDr\.? ?med\b\.?|\bM[eé]dico[ -]Cirujano\b|Doctor of (?:Medicine|Osteopathic)|\b[Mm]edical (?:degree|[Dd]octor)"))


def doctor_kinds(text: str) -> tuple[str, ...]:
    """Which professional doctorates a line names: an MD, a PharmD and a DVM are three different people (science audit 3, R8)."""
    return tuple(kind for kind, rule in _KINDS if re.search(rule, _STATE.sub(" ", _TOWN_STATE.sub(" ", text))))


_SUBJECT_WORD = re.compile(r"(?:olog|onom|ics\b|istry|science|engineering|studies|education|business|administration|history|english|literature|philosoph|mathemat|math\b|psych|nursing|medicine|law\b|art\b|arts\b|music|design|"
                           r"communication|journalism|finance|account|marketing|management|econom|health|agricultur|geograph|botan|horticult|nutrition|pharmac|biotech|neurosci|informatics|statistic|physics|chemi|bio|genetic|policy|"
                           r"linguistic|architecture|forestry|toxicolog|epidemiolog|veterinar|kinesiolog|anthropolog|language)", re.I)


def _named(text: str, sure: bool) -> str:
    text = " ".join(text.split()).strip(" ,.;:-&/")
    text = re.sub(r"^(?:the )?(?:field|area) of ", "", text, flags=re.I)
    return text if len(text) > 2 and text[:1].isupper() and (sure or not _HEADING.match(text)) and not _NO_SUBJECT.search(text) and len(text.split()) <= 8 and (sure or _SUBJECT_WORD.search(text)) else ""


_WIDE = re.compile(r"(?:Public Health|Business Administration|Business|Engineering|Education|Health Sciences?|Applied Sciences?|Natural Sciences?|Medical Sciences?|Biomedical Sciences?|Nursing)", re.I)
_DEGREE_WORDS = re.compile(r"^\W*(?:(?:Ph\.?\s?D|[BM]\.?S\.?E|D\.?Phil|M\.?D|Sc\.?D|[BM]\.?\s?S\.?\s?c?|A\.?A\.?S|[BMA]\.?\s?A|A\.?B|A\.?S|BBA|M\.?Eng|B\.?Eng|B\.?Tech|M\.?Tech|M\.?Res|M\.?Phil|MSci|MChem|MPhys|MBiol|Sc\.?[MB]|MHS|MCR|B\.E|B\.?Pharm|MPH|MSE|BSE|Pharm\.?D)\b\.?|"
                           r"(?:Bachelor|Master|Doctor|Associate)(?:['’]?s)?(?: of (?:Science|Arts|Applied Science|Philosophy|Engineering)(?= |$))?(?: degree)?\b|candidate\b|student\b)\W*", re.I)


def subject_of(line: str, below: Sequence[str] = ()) -> str:
    """What the degree on this line is in, or "" when it does not say so for sure. Never the school (science audit 2, N4)."""
    text = re.sub(r"\((?:hons?|honou?rs|distinction)\.?\)", " ", _BLANK.sub(" ", line), flags=re.I)
    text = re.split(r"(?:,|;|\band|\bwith an?|\|)?\s*\bminor", text, flags=re.I)[0]
    for rule in (_IN, _OF):
        for m in rule.finditer(text):
            if found := _named(m["s"], sure=True):
                if _WIDE.fullmatch(found):   # "Master of Public Health, Epidemiology": the wide name of the degree, then what it was in
                    after = re.match(r"\s*(?:,|\(|:|[-–—]|\|)\s*(?:concentration in |emphasis in |track in |major in )?([A-Z][A-Za-z&/' -]{2,50}?)(?=\s*(?:,|;|\)|\||[-–—]|\d|$))", text[m.end("s"):])
                    more = _named(after[1], sure=False) if after and not _SCHOOL.search(after[1]) else ""
                    return f"{found}, {more}" if more and more != found else found
                return found
    if re.search(r"\bM\.?B\.?A\b", text):
        return "Business Administration"
    text = _WHEN.sub(" | ", text)
    for at, _, _ in reversed(_mentions(text)):
        text = f"{text[:at]} | {text[at:]}"
    for part in re.split(r"[,;|•·–—()'’]| - |: |\d+", re.sub(r"(?<=\w)['’](?=s\b)", "\u02bc", text)):   # "B.S. Biology", "BS, Computer Science"
        part, was = part.strip().replace("\u02bc", "'"), ""
        while part != was:   # "MS/BS Biology"
            was, part = part, _DEGREE_WORDS.sub("", part)
        school = _SCHOOL.search(part)
        if school:   # "BS Biology Test University": the subject ends at its own last word
            words = part[:school.start()].split()
            last = max((k for k, w in enumerate(words) if _SUBJECT_WORD.search(w)), default=-1)
            part = " ".join(words[:last + 1]) if last >= 0 and not re.match(r"(?i)of\b", part) else part
        if found := _named(part, sure=False):
            return found
    for text in below:   # "Bachelor of Science" and, under it, "Major: Chemical Engineering"
        m = re.search(rf"\bmajor(?:ing)?(?: in)?:?\s+(?P<s>[A-Z][A-Za-z&/' -]{{2,60}}?){_DELIM}", text, re.I)
        if m and (found := _named(m["s"], sure=True)):
            return found
        if text is below[0] and len(text.split()) <= 5 and not re.search(r"\d|\||\w(?:ist|ian|er|or)$", text) and (found := _named(text, sure=False)):   # "Biotechnology", alone on the next line
            return found
    return ""


_FIELD_OF = tuple((t.key, pattern(t)) for t in (*DISCIPLINES, *STUDIES))


# A wide subject stands for the fields that people who studied it work in, for ordering only: nobody is told they studied genetics.
_LEADS_TO = {"biology": "molecular_biology genetics microbiology physiology biotechnology", "life_science": "molecular_biology genetics microbiology biochemistry physiology biotechnology", "physical_science": "chemistry physics", "health_science": "epidemiology clinical_research physiology",
             "plain_statistics": "statistics", "general_mathematics": "mathematics", "data_science": "statistics machine_learning bioinformatics", "food_science": "microbiology chemistry", "pharmaceutics": "pharmacology", "medical_technology": "microbiology clinical_research",
             "engineering": "mechanical_engineering", "economics": "social_science"}


def works_in(fields: Sequence[str]) -> tuple[str, ...]:
    own = [f for f in fields if f not in _LEADS_TO]
    return tuple(own) or tuple(dict.fromkeys(k for f in fields for k in _LEADS_TO.get(f, "").split()))


def fields_of(subject: str) -> tuple[str, ...]:
    return tuple(key for key, rule in _FIELD_OF if rule.search(subject))


# What may stand before a degree on the person's own line: nothing, a date, a school, a place, a subject, another degree, or "I hold a".
_LEAD_IN = re.compile(r"^(?:\W*(?:\d(?:st|nd|rd|th)|candidate|student|combined|integrated|accelerated|i|i'm|i am|earned|received|completed|completing|hold(?:s|ing)?|awarded|obtained|pursuing|currently|working toward|studying|studied|graduated|with|have|has|an?|my|the|degrees?|dual|joint|combined|second|first|accelerated|"
                      r"honou?rs|highest|education|academic|expected|anticipated|incoming|current|full[- ]time|part[- ]time|final|third|fourth|fifth|second|year|class|of|and|in|for|from|to|at|present|now|gpa|minor|major|summa|magna|cum|laude|international|online|executive)\W*)*$", re.I)
_DATES = re.compile(r"\b(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|spring|summer|fall|winter)\b\.?|(?:19|20)\d\d|\d{1,2}/\d{2,4}|present|now|current|expected|anticipated|to|until|since)\b", re.I)
_NAME = re.compile(r"^(?:Drs?\.?\s+|Prof(?:essor)?\.?\s+|by |with |of )?(?:[A-Z][\w'’.-]*|van|von|de|der|den|la|le|bin|al)(?:\s+(?:[A-Z][\w'’.-]*|van|von|de|der|den|la|le|bin|al)){1,5}$")
_NOT_HAD = re.compile(r"\b(?:will (?:begin|start|enroll)|credits? toward|units toward|toward an?|summer school|starting in)\b|\b(?:assistant|coordinator|administrator|officer|secretary|manager)\b[^|;]{0,60}\bprogram\b|\b(?:appl(?:ied|ying|y|ication) (?:to|for)|admitted|accepted|considering|interested|prepar\w+|trained by|coursework (?:toward|towards|for|in)|course|seminar)\b|\b(?:Ph\.?\s?D|doctoral|graduate|master['’]?s?|bachelor['’]?s?) (?:coursework|courses?|classes|units|credits)\b|\b(?:Ph\.?\s?D|doctoral|graduate|master['’]?s?|bachelor['’]?s?|science)[- ]level\b|\b(?:goal|goals|aim|plan(?:s|ning)?|hop(?:e|ing)|want|wish|intend\w*|aspir\w+|eventually|honorary|father|mother|husband|wife|spouse|married|brother|sister|son|daughter|preferred|requirements?|required)\b|\b(?:Ph\.?\s?D|doctoral|master['’]?s?) (?:certificate|theses|dissertations?)\b|\b(?:edited|reviewed|proofread|formatted|prepared|supported|administered|mentored|tutored|supervised|taught|coordinat\w+|admissions|scribe)\b|\b(?:Ph\.?\s?D|doctoral|master'?s?) (?:programs|students|candidates|scientists|researchers)\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:Diplom(?!a\b)\w*|Magister|Lizen[cz]iat\w*|Laurea|Maestr[ií]a|Doktor\w*|Kandidat\w*|Candidate of Sciences|Habilitation|Specialist degree|Maîtrise|Tohtori)\b")
_ANY_LEVEL = re.compile("|".join(f"(?i:{rule})" if level == "md" else rule for level, rule in _WORDS) + r"|(?<![\w-])(?:MD|DO|MS|MA|BS|BA|AB|AA|AS)\b")


def _whose(line: str, top: bool) -> str:
    """"own", "ask" or "other": whose the degree on a line is (final check, F1). It is the person's when nothing stands before it but dates,
    schools, places, subjects and other degrees. After somebody's name it is that person's, except in the name at the very top. When neither
    is clear the person is asked: a wrong degree misleads everywhere, and a question only costs a moment."""
    if _NOT_HAD.search(line):
        return "other"
    named = _mentions(line)
    if not named:
        return "ask"
    before = re.sub(r"(?:,\s*(?:MD|DO|MS|MA|BS|BA|RN|MBA|MPH))+\s*,\s*$", ", ", line[:named[0][0]])   # "Mary Roe, MD, PhD"
    opened = before.rfind("(") > before.rfind(")")
    cells = [c.strip(" .:•*-–—\t") for c in re.split(r"[|,;()\t]| [-–—] |[–—]|: ", before)]
    cells = [c for c in cells if c]
    names = [c for c in cells if _NAME.match(c) and not _SCHOOL.search(c) and not _SUBJECT_WORD.search(c) and not _DATES.search(c) and not _ANY_LEVEL.search(c)]
    if top and names and len(cells) == 1:
        return "own"
    if cells and re.search(r"\b(?:to|for|with|by|under|of) (?:Drs?\.?\s+|Prof(?:essor)?\.?\s+)?[A-Z][\w'’.-]*(?: [A-Z][\w'’.-]*){1,3}$", cells[-1]) and not _SCHOOL.search(cells[-1]) and not _SUBJECT_WORD.search(cells[-1].split(" of ")[-1]):
        return "other"   # "Research Assistant to Mary Roe, MD, PhD"
    if names and names[-1] == cells[-1]:
        return "ask" if not opened and not re.search(r"\b[A-Z]\b\.?", names[-1]) and len(names[-1].split()) == 2 and not re.match(r"Dr|Prof|by |with |of ", names[-1]) and len(cells) == 1 and _WHEN.search(line) else "other"   # "Johns Hopkins, PhD, 2019"
    dated = lambda c: not re.sub(r"[\W\d_]+", "", _DATES.sub(" ", c))  # noqa: E731 - a cell of dates and nothing else
    if opened and cells and not re.search(r"\b(?:program(?:me)?|track|pathway)\b", cells[-1], re.I) and not all(_SCHOOL.search(c) or _SUBJECT_WORD.search(c) or dated(c) for c in cells):
        return "other"
    clear = all(_SCHOOL.search(c) or dated(c) or _SUBJECT_WORD.search(c) and len(c.split()) <= 6 or _LEAD_IN.match(c + " ") or re.fullmatch(r"[A-Z]{2}|\d[\d. /-]*|[A-Z][\w.'’-]+", c) for c in cells)
    return "own" if clear else "ask"


# Bare capitals that mean a degree only where they stand as one. "MS" is also an instrument, so it needs a subject, a school or a date beside it.
_MS_TOOL = re.compile(r"\bMS\b(?=,? (?:LC|NMR|GC|HPLC|UPLC|UV|IR|FTIR)\b| (?:analys[ie]s|data|spectra\w*|operation|methods?|instruments?|systems?|proteomics|imaging|maintenance)\b| \((?!Hons|Biolog|Chem|Phys)[A-Z])|"
                      r"\b(?:LC|NMR|GC|HPLC|UPLC|UV|IR)(?:,| and|,? &) MS\b")
_ALIKE = re.compile(r"[\s/&,+·•()–—-]*(?:and\b[\s/&,+-]*)?")
_HIGH = re.compile(r"\b(?:high school|secondary school|preparatory school|grammar school|gymnasium|GED|A[- ]?levels?|GCSEs?|HSC|SSLC|WASSCE|Abitur|baccalaur[eé]at|12th|10th)\b", re.I)
_DETAIL = re.compile(r"\b(?:awards?|scholar\w*|dean['’]?s|honou?rs? (?:society|list)|prize|thesis|dissertation|coursework|courses?|gpa|residency|fellow\w*|certificate|publication|presented|advis[eo]r|member|exchange|abroad|intern\w*|assistant|technician)\b", re.I)
_ASIDE = re.compile(r"\([^()]*\b(?:withdr\w+|transferred|left|supervised|advis\w+|mentor\w*|under|converted|equivalent)\b[^()]*\)", re.I)
_GAVE_UP = re.compile(r"\b(?:withdr\w+|transferred|left|converted)\b", re.I)
_AFTER = re.compile(r"\b(?:thesis|dissertation|(?:co-?)?advis[eo]rs?|committee|(?:co-?)?supervis\w+|(?:co-?)?mentor\w*)\b\s*(?::|\bby\b|-)|\bunder (?=(?:Dr|Prof)?\.? ?[A-Z])", re.I)
_QUOTED = re.compile(r"\u201c[^\u201c\u201d]{0,200}\u201d|\"[^\"]{0,200}\"")   # the title of a paper
_LABEL = re.compile(r"^\W*(?:education|qualifications?|academic (?:background|qualifications?))\s*(?::|\s[-–—]|[–—])\s*(?=\S)", re.I)
_EDU_WORD = re.compile(r"\b(?:educat\w+|academics?|qualifications?|credentials|degrees|ausbildung|formaci[oó]n|schooling|training)\b", re.I)
_EDU_WITH = frozenset("education educational academic academics profile background history record records training qualification qualifications credentials degrees degree and with dates honors honours awards certifications certification professional formal ausbildung "
                      "formación formacion académica academica studies summary relevant my the schooling details experience licensure".split())
_OTHER_HEAD = re.compile(r"\b(?:experience|employment|career|skills|instruments|instrumentation|software|techniques|publications|posters|presentations|patents|awards|honou?rs|references|projects|certifications|certificates|licen[sc]ure|licen[sc]es|leadership|activities|"
                         r"memberships|affiliations|languages|interests|objective|summary|profile|contact|volunteering|berufserfahrung|employment history|work history)\W*$", re.I)
_KEEP = {k.upper(): k for k in "PhD MD DO BS BA MS MA AA AB AAS BSc MSc MBA MPH BBA PharmD DVM DDS DMD MBBS BDS BVSc BSN MSN MSE BSE BFA PsyD DrPH MPhil DPhil MEng BEng BTech MTech MRes GPA UC MIT CSU NIH ABD ScD ScB ScM MHS BPharm".split()}
_SMALL = frozenset("OF IN AND WITH FROM AT THE FOR TO ON BY".split())
_YEAR_OF_STUDY = r"(?:freshman|sophomore|junior|senior)"
_STUDENT_NOW = re.compile(rf"^(?:(?:a |an )?(?:rising|current|college|university|incoming|second-year|third-year|fourth-year|first-year) )?{_YEAR_OF_STUDY}\b(?=.{{0,80}}\b(?:studying|major(?:ing)?|student|at|in)\b)|\b(?:undergraduate|college|university) student\b|"
                          r"\bstudent at\b|\b(?:double )?major\b|\bmajoring in\b", re.I)
_IN_NOW = re.compile(r"\b(?:studying|majoring in|major in|major:|student of|degree in)\s+(?P<a>[A-Z][A-Za-z&' -]{2,50}?)(?=\s*(?:[,.;(|]|\bat\b|\bwith\b|\bminor|$))|(?:^|[,;|(]\s*)(?P<b>[A-Z][A-Za-z&' -]{2,50}?) (?:major|student)\b")
_PRO_STUDENT = re.compile(r"\b(?:medical|dental|veterinary|pharmacy) student\b", re.I)


def _plain(row: str) -> str:
    """A line in capitals as ordinary words, so "BACHELOR OF SCIENCE, CHEMISTRY" reads like any other."""
    if row != row.upper() or sum(c.isalpha() for c in row) < 7:
        return row

    def word(m: re.Match[str]) -> str:
        w = m[0]
        if w in _KEEP and not (w in ("DO", "AS") and m.start()):
            return _KEEP[w]
        return w.lower() if w in _SMALL or w == "AS" else w if len(w) == 2 and "." not in w else w[0] + w[1:].lower()
    text = re.sub(r"\bPH\.\s?D", "Ph.D", row)
    return re.sub(r"[^\W\d_]+(?:['’]S\b)?", lambda m: m[0] if m[0] in ("Ph",) else word(m), text)


def _mentions(line: str) -> list[tuple[int, int, str]]:
    """Every degree a line names, in order, with its place."""
    blank = lambda m: " " * len(m[0])  # noqa: E731
    text = _MS_TOOL.sub(blank, _STATE.sub(blank, _TOWN_STATE.sub(blank, _BLANK.sub(blank, line))))
    found = [(m.start(), m.end(), level) for level, rule in _LEVELS for m in rule.finditer(text)]
    for m in _SHORT_USE.finditer(text):
        # a bare "MS," needs something of a degree around it: a school, a date or "in <Subject>"
        if re.match(r"\s+in\s+[A-Z]|\s+degree|/(?:MD|MS|MA|BS|BA|Ph)", text[m.end():]) or _SCHOOL.search(line) or _WHEN.search(line) or len(line.split()) <= 6:
            found.append((m.start(), m.end(), _SHORT[m[1]]))
    out: list[tuple[int, int, str]] = []
    for x in sorted(found, key=lambda x: (x[0], -x[1])):
        if not out or x[0] >= out[-1][1]:
            out.append(x)
    return out


def _levels(line: str) -> list[str]:
    return list(dict.fromkeys(x[2] for x in _mentions(line)))


@dataclass(frozen=True)
class _Said:
    """One degree as a line says it: its levels ("MD/PhD" is two), and the part of the line that is about it."""
    levels: tuple[str, ...]
    part: str
    dated: str   # the words its date may stand in


def _no_aside(line: str) -> str:
    """The line without what it says in brackets of another degree or another person. "PhD in Chemistry (withdrew)" keeps its brackets: they
    are about the PhD itself; in "MS in Biology (transferred from PhD program)" they are not."""
    def keep(m: re.Match[str]) -> str:
        outside = set(_levels(line[:m.start()] + " " + line[m.end():]))
        within = {*_levels(m[0]), *(_SHORT[w] for w in re.findall(r"\b(?:MD|DO|MS|MA|BS|BA)\b", m[0]))}
        return m[0] if _GAVE_UP.search(m[0]) and (not within or outside & within) else " "
    return _ASIDE.sub(keep, line) if "(" in line else line


def _said_in(line: str) -> list[_Said]:
    text = _no_aside(line)
    found = _mentions(text)
    if not found:
        return []
    cut = next((m.start() for m in _AFTER.finditer(text) if m.start() > found[0][0]), len(text))
    found = [x for x in found if x[0] < cut]
    groups: list[list[tuple[int, int, str]]] = []
    for x in found:   # "MD/PhD", "Bachelor of Science - BS": side by side they are one entry
        if groups and _ALIKE.fullmatch(text[groups[-1][-1][1]:x[0]]):
            groups[-1].append(x)
        else:
            groups.append([x])
    ends = [g[0][0] for g in groups[1:]] + [len(text)]
    parts = [text[g[0][0]:end] for g, end in zip(groups, ends)]
    own_dates = len(groups) > 1 and all(_WHEN.search(p) for p in parts)   # "PhD (Genetics) 2018, MS (Biology) 2013"
    out = []
    for n, (g, part) in enumerate(zip(groups, parts)):
        if n:   # "PhD in Genetics, 2018, with Joan Ives, PhD": the second is somebody else's
            between = re.split(r"[|,;()]| [-–—] ", text[groups[n - 1][-1][1]:g[0][0]])
            between = [b.strip(" .:-–—") for b in between if b.strip(" .:-–—")]
            if between and _is_name(re.sub(r"^.*\b(?:with|by|and|to|for|of) ", "", between[-1])):
                continue
        out.append(_Said(tuple(dict.fromkeys(x[2] for x in g)), part if len(groups) > 1 else text, part if own_dates else text))
    return out


def _is_name(cell: str) -> bool:
    return bool(_NAME.match(cell)) and not any(rule.search(cell) for rule in (_SCHOOL, _SUBJECT_WORD, _DATES, _ANY_LEVEL))


def _last_date(text: str) -> tuple[int, int] | None:
    """The latest (year, month) named; a year alone counts to its end."""
    out = []
    for m in _WHEN.finditer(text):
        year = int(m["y"]) if m["y"] else 2000 + int(m["y2"] or m["y3"])
        month = _MONTHS.get((m["m"] or "").lower()[:3]) or _MONTHS.get((m["m"] or "").lower()) or int(m["n"] or m["n2"] or 0) or 12
        out.append((year, month))
    return max(out, default=None)


_BEGUN = re.compile(r"\b(?:since|started|starting|start|began|begun|commenced|from|joined|registered|enrol+ed|admitted|pursuing)\b[\s:,]*(?:in |since |on )?(?:[A-Za-z]{3,9}\.?,? )?(?:0?\d/|1[0-2]/)?(?P<a>(?:19|20)\d\d)|"
                    r"(?P<b>(?:19|20)\d\d)\s*(?:[-–—]|to\b)\s*(?=$|[,;)|]|now\b|date\b|till\b|today\b|onwards?\b|the present\b|ongoing\b)|(?P<c>(?:19|20)\d\d) onwards?\b", re.I)
_STILL = re.compile(r"\b(?:pursuing|on ?going|leave of absence|year [1-7]\b|[1-7](?:st|nd|rd|th)[- ]year|(?:first|second|third|fourth|fifth|final)[- ]year)|\b(?:defen[cs]e|submission|graduation|completion)\b[^.;|]{0,20}\b(?:scheduled|planned|expected)\b", re.I)


_HANGS = re.compile(r"\b(?:Bachelor|Master|Doctor|Associate|Ph\.?D\.?|[BM]\.?S\.?c?\.?|[BM]\.?A\.?)\b.{0,50}\b(?:in|of|and)$")


def _under_way(words: str, now: tuple[int, int]) -> str:
    """"yes" when a line says a degree has begun and gives no end: "since 2023", "2023 to date", "started September 2023". "long" when
    that was more than eight years ago: then it may well be finished, and the person is asked."""
    m = _BEGUN.search(words)
    if m:
        year = int(m["a"] or m["b"] or m["c"])
        rest = [] if _STILL.search(words) else [int(x["y"]) for x in _WHEN.finditer(words[m.end():]) if x["y"]]
        if year <= now[0] and not any(y >= year for y in rest):
            return "yes" if now[0] - year <= 8 else "long"
    return "yes" if _STILL.search(words) else ""


def _head(row: str) -> str:
    """"edu", "other" or "": whether a line is the heading of a part, and of which."""
    words = re.findall(r"[^\W\d_]+", row)
    if not words or len(words) > 6 or re.search(r"\d", row):
        return ""
    if _EDU_WORD.search(row) and all(w.lower() in _EDU_WITH for w in words):
        return "edu" if words[-1].lower() != "experience" else "other"
    m = _HEADING.match(row) if len(words) <= 5 else None
    if m:
        return "edu" if m[1] else "other"
    return "other" if "," not in row and _OTHER_HEAD.search(row) and all(w[0].isupper() or w in ("and", "of", "in", "or") for w in words) else ""


def _in_order(rows: Sequence[str]) -> list[str]:
    """The lines as they are read. A page of two columns, pasted flat, comes as pairs: the left column first, then the right."""
    cells = [[c for c in re.split(r"\s{3,}|\t+", r.strip()) if c] for r in rows]
    if not any(len(c) == 2 and _head(c[0]) and _head(c[1]) for c in cells):
        return [re.sub(r"\s{3,}|\t+", " | ", r.strip()) for r in rows]
    return [c[0] for c in cells if c] + [c[1] for c in cells if len(c) == 2]


def _date_for(i: int, rows: Sequence[str], starts: Collection[int], heads: Sequence[str], above: bool) -> str:
    """The words that hold the date of the degree on line i, when the line itself has none. An entry is a school with its degree and its
    date. Where the page puts the school first, the date is on the school's line above; where it puts the degree first, it is below. Taking
    the nearest date without asking which gave a student the next school's date (re-test, finding 1)."""
    stop = lambda j: j in starts or bool(heads[j]) or bool(_HIGH.search(rows[j]))  # noqa: E731
    before = []
    for j in range(i - 1, max(-1, i - 5), -1):
        if stop(j):
            break
        before.append(rows[j])
        if _SCHOOL.search(rows[j]):
            break
    after = []
    for j in range(i + 1, min(len(rows), i + 5)):
        if stop(j) or above and _SCHOOL.search(rows[j]):   # the next school starts the next entry
            break
        after.append(rows[j])
    if above and before and _SCHOOL.search(before[-1]) and i - len(before) - 1 >= 0 and not stop(i - len(before) - 1):   # the date alone, over the school
        over = rows[i - len(before) - 1]
        before += [over] if _WHEN.search(over) and not re.sub(r"[\W\d_]+", "", _DATES.sub(" ", over)) else []
    tells = lambda r: bool(_WHEN.search(r) or _GOING.search(r)) and not _DETAIL.search(r)  # noqa: E731
    first, second = (before, after) if above else (after, before if before and _SCHOOL.search(before[-1]) else [])
    found = next((r for r in (*first, *second) if tells(r)), "")
    if not found and i and not stop(i - 1) and _WHEN.search(rows[i - 1]) and not re.sub(r"[\W\d_]+", "", _DATES.sub(" ", rows[i - 1])):   # "Sep 2010 - Jun 2014" and the degree under it
        return rows[i - 1]
    return found


def _student_line(rows: Sequence[str], heads: Sequence[str], inside: Sequence[bool], now: tuple[int, int]) -> tuple[int, str, str] | None:
    """(line, level being studied, subject) where a person says they are a student without naming a degree: "Rising junior studying Chemistry"."""
    for n, r in enumerate(rows):
        if n > 7 and not inside[n] or heads[n] or len(r) > 160 or re.search(r"\b(?:tutor|advis|mentor|teach|taught|supervis|assist)\w*\b", r, re.I):
            continue
        last = _last_date(r)
        if last and last < now and not _GOING.search(re.sub(r"\bstudent\b", "", r, flags=re.I)):
            continue
        if _PRO_STUDENT.search(r):
            return n, "md", ""
        if _STUDENT_NOW.search(r) and (_SCHOOL.search(r) or re.search(r"\b(?:studying|majoring|major)\b", r)):
            m = _IN_NOW.search(r)
            return n, "masters" if re.search(r"\bgraduate student\b", r, re.I) and not re.search(r"\bundergraduate\b", r, re.I) else "bachelors", _named(m["a"] or m["b"], sure=True) if m else ""
    return None


def read(rows: Sequence[str], today: str) -> Level:
    """The person's level from the lines of their résumé.

    1. The lines that belong to the education part, and the name at the top, are the only ones that count when there is such a part.
    2. Each degree named there is the person's own, somebody else's, or not clear (``_whose``).
    3. Each own degree gets the date of its own entry (``_date_for``): past is finished, to come is being studied, none is not known.
    4. Whatever stays unclear is asked, and never guessed."""
    now = (int(today[:4]), int(today[5:7]))
    said_as = [" ".join(r.split()) for r in _in_order(rows)]
    for n in range(len(said_as) - 1, 0, -1):   # a line broken in the middle: "Master of Science in" and, on the next, "Molecular Biology"
        if len(said_as[n - 1]) < 80 and _HANGS.search(said_as[n - 1]) and said_as[n] and not _head(_plain(said_as[n])):
            said_as[n - 1:n + 1] = [f"{said_as[n - 1]} {said_as[n]}"]
    rows = [_plain(r) for r in said_as]
    heads = [_head(r) for r in rows]
    inside, now_in = [], False
    for n, h in enumerate(heads):
        now_in = h == "edu" if h else now_in
        label = _LABEL.match(rows[n]) if not h else None
        if label:   # "Education: PhD (Genetics) 2018"
            rows[n] = rows[n][label.end():]
        inside.append(now_in and not h or bool(label))
    first = next((n for n, r in enumerate(rows) if r and not re.fullmatch(r"\W*(?:curriculum vitae|cv|r[eé]sum[eé])\W*", r, re.I)), 0)
    read_as = [_OTHERS.sub(" ", _QUOTED.sub(" ", r)) for r in rows]
    for n, r in enumerate(read_as):   # "Mary Roe, Ph.D." is the person only at the very top
        m = _NAMED.match(r)
        if m and n != first and not _SCHOOL.search(m[1]) and not _SUBJECT_WORD.search(m[1]) and not _levels(m[1]):
            read_as[n] = r[m.end():]
    said = [_said_in(r) if len(r) < 260 and not heads[n] and not _LEFT.search(_no_aside(r)) else [] for n, r in enumerate(read_as)]
    whose = [_whose(_no_aside(r), n == first) if said[n] else "" for n, r in enumerate(read_as)]
    top = lambda n: max(RANK[x] for s in said[n] for x in s.levels)  # noqa: E731
    header = first if rows and said[first] and whose[first] == "own" and _TOP_NAME.match(rows[first]) else None
    mine = [n for n in range(len(rows)) if whose[n] == "own"]
    unclear = [n for n in range(len(rows)) if whose[n] == "ask"]
    if any(inside):   # with an education part, a degree named elsewhere is not one the person lists as theirs
        kept = [n for n in mine if inside[n]]
        if kept or header is not None:
            # "MD/PhD Student, Example University, 2023 to present", under the name, is the person's own word on what they do now
            mine = [n for n in mine if inside[n] or n == header or n <= first + 3 and re.search(r"\b(?:student|candidate)\b", rows[n], re.I) and not heads[n]]
            unclear = [n for n in unclear if inside[n]]
    listed = max((top(n) for n in mine if n != header), default=-1)
    foreign = [n for n, r in enumerate(rows) if inside[n] and _ELSEWHERE.search(r) and n not in mine and not _HIGH.search(r)]

    # which side of a degree its school and date stand on: what comes first in the part says it
    lead = next((n for n in mine if n != header and (inside[n] or not any(inside))), None)
    above = False
    if lead is not None:
        j = lead - 1
        while j >= 0 and not heads[j] and j != header and lead - j <= 3 and not _SCHOOL.search(rows[j]):
            j -= 1
        above = j >= 0 and not heads[j] and j != header and lead - j <= 3 and bool(_SCHOOL.search(rows[j])) and (any(inside) or bool(_WHEN.search(rows[j])))
    starts = frozenset(n for n in mine if n != header)
    entries: list[tuple[int, str, _Said, str]] = []   # (line, level, words, finished | going | unknown)
    for n in mine:
        for s in said[n]:
            words = s.dated
            if n != header and not _WHEN.search(words):
                words = f"{words} {_date_for(n, rows, starts, heads, above)}"
            last, says = _last_date(words) if n != header else None, bool(_GOING.search(words))
            under_way = _under_way(words, now) if n != header else ""
            going = last and last > now or under_way == "yes" or says and (last is None or last >= now or re.search(r"\b(present|current|ongoing)\b", words, re.I))
            entries += [(n, level, s, "going" if going else "unknown" if under_way == "long" else "finished" if last or n == header else "unknown") for level in s.levels]
    on_now = {e[1] for e in entries if e[3] == "going"}   # "MD/PhD, 2021 to present" and, under it, "PhD program: Physiology": one degree, still going
    entries = [(*e[:3], "going") if e[3] == "unknown" and e[1] in on_now else e for e in entries]

    doubt = None   # the line to ask about
    if header is not None and listed >= 0 and top(header) > listed:
        doubt = header   # "Ian Moss, PhD", and only a Bachelor's under Education (final check, F4)
    elif unclear and top(max(unclear, key=top)) > listed and (header is None or top(max(unclear, key=top)) > top(header)):
        doubt = max(unclear, key=top)
    elif foreign and max(listed, top(header) if header is not None else -1) < RANK["masters"]:
        doubt = foreign[0]
    rank = lambda e: (RANK[e[1]], e[0] != header, inside[e[0]], -e[0])  # noqa: E731
    done, on, open_ = ([e for e in entries if e[3] == k] for k in ("finished", "going", "unknown"))
    best, now_at = max(done, key=rank, default=None), max(on, key=rank, default=None)
    if doubt is None and not now_at and open_ and (best is None or RANK[max(open_, key=rank)[1]] > RANK[best[1]]):
        doubt = max(open_, key=rank)[0]   # a degree with no date: finished or not is for the person to say

    def held(e: tuple[int, str, _Said, str]) -> Held:
        n, level, s, state = e
        below = []
        for j in (n + 1, n + 2) if n != header and s.part == _no_aside(read_as[n]) else ():
            if j >= len(rows) or j in starts or heads[j]:
                break
            below.append(rows[j])
        subject = "" if n == header else subject_of(s.part, below) if level != "md" else next((x for m in _IN.finditer(s.part) if (x := _named(m["s"], sure=True))), "") if len(s.levels) == 1 else ""
        return Held(level, subject, state != "going", fields_of(subject), next(iter(doctor_kinds(s.part)), "") if level == "md" else "")
    found = [held(e) for e in sorted(entries, key=lambda e: (e[3] == "going", -RANK[e[1]], e[0] == header, e[0]))]
    found.sort(key=lambda h: -RANK[h.degree])
    every: list[Held] = []
    for h in found:   # the name says "PhD", the education part says what in: one degree, and the line that says more speaks for it
        same = next((k for k, o in enumerate(every) if o.degree == h.degree and o.done == h.done and (not o.subject or not h.subject or o.subject == h.subject) and (not o.kind or not h.kind or o.kind == h.kind)), None)
        if same is None:
            every.append(h)
        else:
            every[same] = Held(h.degree, every[same].subject or h.subject, h.done, every[same].fields or h.fields, every[same].kind or h.kind)
    all_held = tuple(every)
    if doubt is not None:
        kept = tuple(h for h in all_held if RANK[h.degree] < RANK["phd"]) if doubt == header else all_held
        return Level("", "", said_as[doubt][:240], False, held=kept)
    if not entries:
        now_a = _student_line(rows, heads, inside, now)
        if now_a:
            n, level, subject = now_a
            h = Held(level, subject, False, fields_of(subject))
            return Level("none" if level == "bachelors" else "bachelors", "undergraduate" if level == "bachelors" else "graduate", said_as[n][:240], True, subject, h.fields, (h,))
        some = next((n for n, r in enumerate(rows) if inside[n] and re.search(r"\bsome college\b|\bno degree\b|\bdid not (?:finish|complete|graduate)\b", r, re.I)), None)
        if some is not None:
            return Level("none", "", said_as[some][:240], True)
        school = next((n for n, r in enumerate(rows) if inside[n] and _HIGH.search(r)), None)
        part = [n for n, r in enumerate(rows) if inside[n] and r]
        if school is not None and all(_HIGH.search(rows[n]) or not _SCHOOL.search(rows[n]) for n in part):
            return Level("none", "", said_as[school][:240], True)
        return Level("", "", said_as[part[0]][:240], False) if part else Level()   # an education part with no degree we can read: ask
    student = "" if now_at is None else "graduate" if now_at[1] in ("masters", "phd", "md") else "undergraduate"
    together = not best and any(e[1] == "bachelors" or e[1] == "masters" and re.search(r"\bintegrated\b|\b4 ?\+ ?1\b|\b5[- ]year\b", e[2].part, re.I) for e in on)   # "Combined BS/MS, expected 2027": no degree yet
    student = "undergraduate" if together else student
    degree = best[1] if best else "bachelors" if student == "graduate" else "none"
    source = now_at or best
    main = next((h for h in all_held if h.done == (source[3] == "finished") and h.degree == source[1]), Held(source[1]))
    chief = next((h for h in all_held if h.done and h.degree == degree), None) or (main if not best else Held(degree))
    return Level(degree, student, said_as[source[0]][:240], True, chief.subject, chief.fields, all_held)


# Broad areas, used only to say "close" or "different" when a person's subject is not one the posting names.
_AREAS = {
    "life": "computational_biology bioinformatics genomics genetics molecular_biology systems_biology structural_biology neuroscience computational_neuroscience immunology microbiology biochemistry pharmacology "
            "toxicology biotechnology clinical_research epidemiology physiology cancer plant_animal_science biomedical_engineering biology life_science health_science food_science pharmaceutics medical_technology",
    "physical": "chemistry biochemistry materials_science physics chemical_engineering energy aerospace earth_science environmental_science physical_science pharmaceutics",
    "computing": "computational_biology bioinformatics computational_neuroscience mathematics statistics machine_learning computer_science plain_statistics data_science general_mathematics",
    "engineering": "robotics electrical_engineering mechanical_engineering chemical_engineering biomedical_engineering aerospace materials_science energy engineering",
    "social": "behavioral_science social_science stem_education economics", "business": "business"}
_AREA_WORDS = (("life", r"biolog|life science|zoolog|botan|biomedic|nutrition|nursing|medicine|pharmac|veterinar|horticult|agricultur|plant|animal|kinesiolog|health"), ("business", r"business|financ|account|marketing|management|commerce|communication"),
               ("engineering", r"engineering"), ("computing", r"information (systems|technology)|data science|software|informatics|math|statistic"),
               ("arts", r"history|english|literature|\barts?\b|music|philosoph|language|design|\blaw\b|journalism"))
# a posting that asks for "a life science" takes every subject in that area
_WHOLE = {"life_science": {"life"}, "physical_science": {"physical"}, "engineering": {"engineering"}, "any_science": {"life", "physical", "computing", "engineering"}, "health_science": {"life"}}


def areas(fields: Sequence[str], subject: str = "") -> set[str]:
    found = {area for area, keys in _AREAS.items() if set(fields) & set(keys.split())}
    return found or {area for area, words in _AREA_WORDS if re.search(words, subject, re.I)}


_SAME = {"plain_statistics": "statistics", "general_mathematics": "mathematics", "pharmaceutics": "pharmaceutics"}


def subject_fit(subject: str, fields: Sequence[str], asked: Sequence[str], line: str = "") -> str:
    """"match", "near", "far" or "unknown": the person's subject against the fields of study a posting names. Their own word in the
    posting's own line settles it before any field is compared."""
    if not subject and not fields:
        return "unknown"
    if subject and re.search(rf"(?:^|[,;:/(]|\b(?:in|or|and|of|as|e\.g\.|including))\s*{re.escape(subject)}\b", line, re.I):
        return "match"
    mine, theirs = {_SAME.get(f, f) for f in fields}, {_SAME.get(f, f) for f in asked}
    if mine & theirs:
        return "match"
    here = areas(fields, subject)
    exact = theirs - _WHOLE.keys()
    if any(here & _WHOLE[k] for k in theirs & _WHOLE.keys() if k != "any_science" or not exact):
        return "match"   # "a scientific discipline" alone takes any science; after a list of subjects it means one near them (science audit 3, R12)
    if here and theirs and not exact:
        return "far"
    return "unknown" if not here else "near" if here & areas([k for k in asked if k != "any_science"] or list(asked)) else "far"


def reads_as_phd(line: str, held: Sequence[Held]) -> bool:
    """Whether what they are studying now is a doctorate, and not a Master's."""
    now = [h.degree for h in held if not h.done]
    return "phd" in now or "phd" in _levels(line)


def best_fit(held: Sequence[Held], asked: Sequence[str], line: str, rank: int) -> tuple[str, Held | None]:
    """(how the subject fits, the degree it is about), over every degree high enough and what is being studied now."""
    order = ("match", "near", "unknown", "far")
    tried = [(subject_fit(h.subject, h.fields, asked, line), h) for h in held if RANK[h.degree] >= rank or not h.done]
    return min(tried, key=lambda x: (order.index(x[0]), not x[1].done, -RANK[x[1].degree]), default=("unknown", None))
