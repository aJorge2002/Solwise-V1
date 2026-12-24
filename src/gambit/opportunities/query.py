"""Read a typed sentence into parts the user can see and remove (2026-12-23). Rules only, no AI.

What it is sure of becomes a filter shown as a chip: a level, a type, a place, remote, paid. Subjects become topics. "Preferably"
turns a filter into a preference that only orders results. Anything else stays as plain words that every result must contain, so
nothing typed is dropped in silence. What no source covers is said."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field

from gambit.opportunities.taxonomy import STUDIES, BY_KEY, FUNDING_TYPES, STATES, TERMS, alike, pattern

MAX_CHARS = 300
_JOBS = ("internship", "postdoc", "research_position")
# short everyday names people type, beyond the registry's own phrases
_ALIASES = {"ai": "machine_learning", "ml": "machine_learning", "comp bio": "computational_biology", "mass spec": "mass_spec", "compbio": "computational_biology", "biotech": "biotechnology",
            "bio-tech": "biotechnology", "neuro": "neuroscience", "oncology": "cancer", "cancer": "cancer", "stats": "statistics", "drug development": "pharmacology",
            "biomedical ai": "machine_learning", "software development": "computer_science", "scientific software": "computer_science", "public health": "epidemiology",
            "microscopy": "microscopy", "climate": "environmental_science", "bioengineering": "biomedical_engineering", "math": "mathematics", "biology": "biology", "marine biology": "plant_animal_science", "zoology": "plant_animal_science", "botany": "plant_animal_science"}
_TYPE = ((r"(?:career|early career|research career) (?:development |transition |enhancement )?awards?", ("career_award",)), (r"(?:research )?training (?:programs?|grants?|awards?)|traineeships?", ("training",)), (r"internships?|interns?|co-?ops?", ("internship",)), (r"fellowships?|fellows?", ("fellowship",)), (r"(?:research )?funding|fundings?", tuple(sorted(FUNDING_TYPES))),
         (r"(?:research )?grants?", ("grant", "training")), (r"prizes?|competitions?|challenges?", ("challenge",)), (r"(?:r&d |research )?solicitations?", ("contract", "grant")),
         (r"(?:research )?(?:positions?|jobs?|roles?|employment|openings?)", _JOBS))
_CAREER = ((r"undergrad(?:uate)?s?(?: students?)?|college students?|sophomores?", "undergraduate"),
           (r"(?:grad(?:uate)?|ph\.?d\.?|doctoral|master'?s) students?|predoctoral", "graduate"),
           (r"early[- ]stage investigators?|new investigators?|(?:new|junior|early[- ]career) (?:faculty|investigators?|professors?)|assistant professors?|faculty", "faculty"),
           (r"post-?docs?|postdoctoral(?: (?:researchers?|fellows?|appointments?))?", "postdoctoral"), (r"entry[- ]level|early[- ]career|new grads?|recent grad(?:uate)?s?", "entry"))
_SMALL_BUSINESS = r"(?:sbir|sttr)(?:\s?(?:/|and|or)\s?(?:sbir|sttr))?(?: phase (?:i{1,3}|[123]))?(?: (?:grants?|funding|awards?|programs?|contracts?))?"
_WORK = ((r"(?:fully )?remote(?:ly)?|work from home", "remote"), (r"hybrid", "hybrid"), (r"on-?site|in[- ]person", "onsite"))
_NOT_COVERED = ((r"(?:federal |state |local )?government(?=(?: \w+)? jobs?\b)|federal(?=(?: \w+)? jobs?\b)|usajobs", "government jobs"), (r"research requests?|requests? for (?:scientific )?expertise|open (?:research )?problems?", "research requests"), (r"collaborat(?:ions?|ors?)", "collaboration calls"),
                (r"consulting|consultanc(?:y|ies)|contract research", "consulting projects"), (r"scholarships?", "scholarships"))
_NO_PHD = r"(?:i )?(?:don'?t|dont|do not) have (?:an? |my )?(?:ph\.?d\.?|doctorate)|(?:ph\.?d\.?|doctorate) (?:is )?(?:not (?:required|needed|necessary)|optional)|(?:that )?(?:(?:do(?:es)?|did) not|don'?t|doesn'?t|without|not|no) (?:require|requiring|need|needing)?\s?(?:an? )?(?:ph\.?d\.?|doctorate)(?: (?:required|needed))?"
# "no biology background needed" rules nothing out and asks for nothing
_NOT_NEEDED = r"no (?:prior |previous )?((?:[\w-]+ ){0,3}?)(?:background|experience|knowledge|degree)(?: (?:is )?(?:needed|required|necessary))?|(?:background|experience|knowledge|degree) not (?:needed|required|necessary)"
_ON_THE_WAY = r"(?:moving|move|transition\w*|going|stepping) (?:in)?to (?:an? |the |their )?(?:first |new )?(?:faculty|independent|tenure-track|academic)(?: (?:positions?|careers?|roles?|jobs?))?"
_COMPANY = r"(?:to |for )?(?:start(?:ing)?|launch(?:ing)?|found(?:ing)?) (?:an? |my |our )(?:[\w-]+ )?(?:company|business|start-?up)|(?:for |as )?(?:an? |my |our |the )?(?:[\w-]+ )?(?:start-?ups?|small (?:business(?:es)?|compan(?:y|ies)))"
_VISA = r"(?:that |who |which )?(?:can |will |could )?(?:sponsor(?:s|ing)? (?:an? |my )?(?:h-?1b|work|opt)?(?: )?visas?|sponsor(?:s|ing)? (?:an? |my )?h-?1b|visa sponsor(?:s|ship|ed)?|(?:h-?1b|opt|stem opt)(?: visas?)?(?: sponsor(?:s|ship)?)?|(?:with )?sponsorship)"
_FUNDERS = {"NSF": "National Science Foundation", "NIH": "National Institutes of Health", "NASA": "NASA"}
_PREFER = re.compile(r"\b(?:preferably|ideally|prefer(?:red|ring)?|if possible)\b", re.I)
# A region is the cities postings name, so "Southern California" never answers with San Francisco.
REGIONS = {
    "Southern California": ("San Diego", "La Jolla", "Los Angeles", "Irvine", "Pasadena", "Santa Barbara", "Carlsbad", "Thousand Oaks", "Long Beach", "Torrance", "Riverside"),
    "Bay Area": ("San Francisco", "Palo Alto", "Berkeley", "Emeryville", "Oakland", "Alameda", "San Carlos", "Redwood City", "Foster City", "Fremont", "Hayward", "Menlo Park", "Mountain View",
                 "Sunnyvale", "San Jose", "Pleasanton", "Brisbane, C", "Burlingame", "San Mateo"),
    "Central Valley": ("Fresno", "Clovis", "Sacramento", "Davis", "Modesto", "Merced", "Bakersfield", "Stockton"),
    "Boston area": ("Boston", "Cambridge, M", "Somerville", "Watertown", "Waltham", "Woburn", "Lexington, M", "Bedford, M"),
}
# A country is what a posting's place says of it: its name, or a city there that postings give alone (re-test, finding 4).
COUNTRIES = {
    "United States": r"United States|USA?|U\.S\.", "Switzerland": r"Switzerland|Geneva|Gen[eè]ve|Z[uü]rich|Basel|Lausanne|Visp", "Germany": r"Germany|Deutschland|Berlin|Munich|M[uü]nchen|Mannheim|Hamburg|Heidelberg|Frankfurt",
    "United Kingdom": r"United Kingdom|UK|England|Scotland|Wales|London|Oxford|Teddington|Edinburgh|Manchester", "Canada": r"Canada|Ontario|Toronto|Montr[eé]al|Vancouver|Qu[eé]bec|British Columbia", "France": r"France|Paris|Lyon|Strasbourg|Grenoble",
    "India": r"India|Hyderabad|Bangalore|Bengaluru|Pune|Mumbai|Chennai", "Japan": r"Japan|Tokyo|Osaka|Kyoto|\u5317\u6d77\u9053|\u6771\u4eac", "Netherlands": r"Netherlands|Amsterdam|Leiden|Utrecht|Rotterdam", "Ireland": r"Ireland|Dublin|Cork", "Spain": r"Spain|Madrid|Barcelona",
    "Italy": r"Italy|Milan|Rome", "Belgium": r"Belgium|Brussels|Leuven|Ghent", "Denmark": r"Denmark|Copenhagen", "Sweden": r"Sweden|Stockholm|Gothenburg|Uppsala", "Austria": r"Austria|Vienna", "Singapore": r"Singapore", "China": r"China|Shanghai|Beijing|Shenzhen|Suzhou",
    "South Korea": r"Korea|Seoul", "Australia": r"Australia|Sydney|Melbourne|Brisbane, (?:QLD|Q|A)", "Israel": r"Israel|Tel Aviv|Rehovot", "Brazil": r"Brazil|S[aã]o Paulo", "Mexico": r"Mexico(?! City, MO)", "Poland": r"Poland|Warsaw|Krak[oó]w", "Portugal": r"Portugal|Lisbon",
}
# Cities as postings write them, for what people type short (re-test 3)
CITIES = {"Los Angeles area": r"Los Angeles|Pasadena|Torrance|Long Beach|Burbank|Santa Monica|Culver City|Thousand Oaks", "Portland, Oregon": r"Portland(?!, M(?:E|aine))", "St. Louis": r"(?:St\.?|Saint) Louis", "New York City": r"(?<![A-Za-z], )New York(?=,|;| City| \(|$| -)|NYC|NY (?:office|\()|Manhattan|Brooklyn", "New York": r"New York|NYC|NY", "Washington, DC": r"Washington,? D\.?C\.?|DC", "Research Triangle": r"Durham|Raleigh|Cary|Chapel Hill|Morrisville|Research Triangle|RTP"}
COUNTRIES["Europe"] = "Europe|EMEA|" + "|".join(COUNTRIES[k] for k in ("Switzerland", "Germany", "United Kingdom", "France", "Netherlands", "Ireland", "Spain", "Italy", "Belgium", "Denmark", "Sweden", "Austria", "Poland", "Portugal"))
_COUNTRY_WORDS = (*((re.escape(k), k, re.I) for k in COUNTRIES), (r"UK|U\.K\.|Great Britain|Britain", "United Kingdom", re.I), (r"(?:the )?USA|(?:the )?U\.S\.A?\.?|(?<=in )(?:the )?us|(?<=across )(?:the )?us", "United States", re.I), (r"(?:the )?US", "United States", 0), (r"swiss", "Switzerland", re.I), (r"the netherlands|holland", "Netherlands", re.I), (r"korea", "South Korea", re.I))


def place_rule(place: str) -> re.Pattern[str]:
    """What a posting's place has to say for it to be in the place that was typed."""
    if place in CITIES:
        return re.compile(rf"(?<!\w)(?:{CITIES[place]})(?!\w)" if place != "New York City" else CITIES[place])
    if place in COUNTRIES:
        return re.compile(rf"(?<![\w])(?:{COUNTRIES[place]})(?![\w])", re.I if place not in ("United States", "United Kingdom") else 0)
    return re.compile("|".join(rf"(?<!\w){re.escape(c)}" for c in REGIONS.get(place, (place,))), re.I)


# Towns people type that may have no posting: they are still a place, and the answer is "none there", never a list from elsewhere
TOWNS = """akron|albany|albuquerque|allentown|anaheim|anchorage|ann arbor|arlington|asheville|athens|atlanta|augusta|aurora|austin|bakersfield|baltimore|baton rouge|berkeley|birmingham|boise|boulder|bozeman|buffalo|burlington|cary|cedar rapids|
champaign|chandler|chapel hill|charleston|charlotte|charlottesville|chattanooga|chicago|cincinnati|cleveland|colorado springs|columbus|corvallis|dallas|dayton|denver|des moines|detroit|duluth|el paso|eugene|evanston|fargo|fort collins|fort wayne|fort worth|
frederick|fresno|gainesville|germantown|grand rapids|green bay|greensboro|greenville|harrisburg|hartford|honolulu|houston|huntsville|indianapolis|iowa city|irvine|ithaca|jacksonville|jersey city|kalamazoo|kansas city|knoxville|la jolla|lafayette|lansing|laramie|
las vegas|lexington|lincoln|little rock|logan|long beach|louisville|lubbock|madison|manhattan kansas|memphis|mesa|miami|milwaukee|minneapolis|missoula|mobile|modesto|morgantown|nashville|new brunswick|new haven|new orleans|newark|norfolk|norman|oakland|oklahoma city|omaha|
orlando|palo alto|pasadena|peoria|phoenix|pittsburgh|princeton|providence|provo|raleigh|reno|richmond|riverside|rochester|rockville|sacramento|saint paul|st paul|salt lake city|san antonio|san jose|santa barbara|santa cruz|santa fe|savannah|scottsdale|seattle|shreveport|
sioux falls|spokane|springfield|stamford|stanford|state college|stockton|syracuse|tacoma|tallahassee|tampa|tempe|toledo|topeka|trenton|tucson|tulsa|tuscaloosa|urbana|virginia beach|wichita|wilmington|winston salem|worcester|gaithersburg|bethesda|davis|fremont|toronto|
montreal|vancouver|oxford|edinburgh|glasgow|manchester|munich|berlin|zurich|basel|paris|amsterdam|dublin|sydney|melbourne|tokyo|singapore|bangalore|mumbai|delhi""".replace("\n", "").split("|")
_REGION_WORDS = ((r"los angeles(?: area| county)?|l\.a\.|greater los angeles", "Los Angeles area"), (r"portland(?:,? (?:oregon|or))?", "Portland, Oregon"), (r"(?:st\.?|saint) louis", "St. Louis"), (r"nyc|n\.y\.c\.?|new york city|manhattan|brooklyn", "New York City"), (r"new york(?: state)?", "New York"), (r"washington,? d\.?c\.?|d\.c\.?", "Washington, DC"), (r"raleigh(?:[ /,&-]| and )+durham|(?:the )?research triangle(?: park)?|rtp", "Research Triangle"),
                 (r"ssf|south sf|south san fran", "South San Francisco"), (r"sf|san fran", "San Francisco"), (r"philly", "Philadelphia"), (r"southern california|so ?cal", "Southern California"), (r"(?:the )?(?:san francisco )?bay area|silicon valley", "Bay Area"), (r"(?:the )?central valley", "Central Valley"),
                 (r"greater boston|(?:the )?boston area", "Boston area"))
# a job title: it means jobs, and its words put the closest titles first; nothing is hidden for not using them
_ROLE = re.compile(r"\b(scientists?|engineers?|technicians?|techs?|nurses?|associates?|assistants?|analysts?|developers?|directors?|managers?|biostatisticians?|statisticians?|bioinformaticians?|biologists?|chemists?|"
                   r"physicists?|coordinators?|fellows?|investigators?|programmers?|specialists?)\b", re.I)
_TITLE = re.compile(r"\b(?:(?:genetic|science|trial|study|project|program|operations|regulatory|software|research|lab|laboratory|clinical|field|medical|data|process|quality|associate|staff|principal|senior|junior|assistant|sample|animal|veterinary|computational|experimental|applied|translational|molecular) ){0,3}"
                    r"(?:scientist|engineer|technician|tech|associate|assistant|analyst|developer|director|manager|coordinator|investigator|programmer|specialist|nurse|writer|counselor|liaison|pathologist|supervisor|operator)s?\b", re.I)
_DOCTOR_JOBS = ((r"pharmacists?", "pharmacist"), (r"veterinarians?|vets?", "veterinarian"), (r"physicians?|doctors?", "physician"), (r"dentists?", "dentist"))
_LOOSE = frozenset("computational experimental applied quantitative translational clinical molecular senior junior staff principal lead associate associates assistant assistants scientist scientists engineer "
                   "engineers technician technicians analyst analysts developer developers director directors manager managers coordinator coordinators specialist specialists programmer programmers "
                   "investigator investigators industry academic based driven advanced modern analysis analyses methods techniques".split())
_STOP = frozenset("""a an the and or but for in of on to with at by from that this which who whose are is be can could i me my we our you your it its as any all some find show search looking look
need want help get give list only include involving involve involves related about around near between into using use uses based accept accepts accepting accepted open opening suitable
matching match matches seeking seek currently research researcher researchers science scientific scientist scientists opportunity opportunities project projects program programs work
working experience experienced skill skills background student students people person study studies new recent technical paid also please where when what how not no do does than other
interdisciplinary field fields area areas topic topics discipline disciplines company companies organization organizations institution institutions university universities lab labs government
expertise knowledge level take takes taking hire hires hiring offer offers offered let lets allow allows welcome welcomes available would like get getting got join apply applying now today
developing develop develops doing another different switching moving move transitioning transition from coming switch switches changing change phd phds doctorate have has had having over above under below more less than least most much many lot make makes salary salaries pays paying industry kind type sort something anything wants wanted wanting without hope hoping try trying able possible career careers graduate graduates grad major majors degree finished graduated graduating recently completed earned done soon what's there's i've ive i'd ill i'll while after before since still actually currently interested am i'm im high school someone anyone people person eligible qualified must should could just really very good best top great new start starting here there somewhere anywhere""".split())


@dataclass(frozen=True)
class Read:
    about: tuple[str, ...] = ()
    filters: dict[str, tuple[str, ...]] = field(default_factory=dict)
    prefer: tuple[str, ...] = ()
    paid: bool = False
    no_phd: bool = False
    place: str = ""
    words: str = ""
    not_covered: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    named: tuple[str, ...] = ()      # "field:word" for a typed word narrower than the field it became: "cancer:leukemia"
    any_topic: bool = False          # "thin films or X-ray diffraction"
    not_state: tuple[str, ...] = ()  # "not in California"
    no_degree: bool = False          # "no degree"
    text: str = ""                   # the sentence as it was read, when a word in it was put right
    takes: str = ""                  # "with an associate's degree": jobs that ask for no more than it: associate | bachelors | masters
    own: tuple[str, ...] = ()        # topics that are only what the person says of themselves: an order, before they are a limit
    closing: tuple[str, int] = ("", 0)   # ("days", 30), ("month", 1): when it closes, for ``place.typed`` to turn into days
    pay: int = 0                     # "over $120k": US dollars a year or more
    sector: str = ""                 # "biotech": the employers that are biotech, pharma or diagnostics companies
    doctor: str = ""                 # "pharmacist jobs": posts that name that degree
    visa: bool = False               # "that sponsor a visa"
    org: str = ""                    # a funder named by its letters
    first: str = ""                  # "sbir": asked for by name, so those notices lead


def _narrower(typed: str, key: str) -> str:
    """The typed words when they say less than the whole field or skill, else ""."""
    return " ".join(typed.lower().split()) if alike(BY_KEY[key], typed) else ""


_RULED_OUT = re.compile(r"(?<![\w-])(?:but )?(?:not|except(?: for)?|excluding|outside(?: of)?|other than)\s+(?:in |at |for |the )*([\w'.-]+(?:\s+(?!and\b|with\b|that\b|for\b|in\b)[\w'.-]+)?)", re.I)


def wanted(text: str) -> str:
    """The sentence without what it rules out: words a person does not want must never put a result first."""
    return " ".join(_RULED_OUT.sub(" ", re.sub(rf"(?<![\w&-])(?:{_NO_PHD})(?![\w&-])", " ", text, flags=re.I)).split())


def looked_for(key: str, typed: str) -> str:
    """The full text query for a narrow word, in the registry's own forms: "medicinal chemist" looks for "medicinal chemi...", and
    "kidney" for "renal" too."""
    # the index keeps words by their stem ("neurodegener"), so a beginning is cut back to be sure to meet it; ``search.mentions`` then reads the text
    words = lambda p: re.findall(r"[^\W_]+", p)  # noqa: E731
    return " OR ".join(f'"{" ".join([*words(p)[:-1], words(p)[-1][:max(4, len(words(p)[-1]) - 4)]])}" *' if p.endswith("*") else f'"{" ".join(words(p))}"' for p in alike(BY_KEY[key], typed))


_DEG = r"(?:ph\.?\s?d\.?|doctorate|doctoral degree|master'?s?|m\.?sc?\.?|m\.?a\.?|m\.?eng\.?|m\.?b\.?a\.?|m\.?p\.?h\.?|bachelor'?s?|b\.?sc?\.?|b\.?a\.?|associate'?s?)"
_END = r"(?=\s*(?:[,.;:?!]|\band\b|\bbut\b|\blooking\b|\bseeking\b|\bsearching\b|\bwho\b|\bwhat\b|\bwhere\b|\bhoping\b|\bwants?\b|\bfrom\b|\bwith\b|\bneeds?\b|\btrying\b|\bin (?:the )?[A-Z]|$))"
# What a person says they have or are is not what they are looking for: "I have a master's in bioinformatics", "nurse looking for ..." (re-test 2, finding 2)
_HAS = re.compile(rf"(?:\b(?:i )?(?:majored|am majoring|majoring) in|\bi (?:major in|studied)|\bi'm majoring in) (?P<c>[a-z][a-z &/-]{{2,50}}?){_END}|\b(?:i(?:'ve| have| hold| got| just| recently| finished| completed| earned)|i'm finishing|with|having|holding|finishing|finished|completed|just|recently) (?:(?:just|recently|got|finished|earned|completed|finishing|have|only) )*(?:an? |my )?"
                  rf"(?:{_DEG}(?: degree)?(?: (?:in|of) (?P<a>[a-z][a-z &/-]{{2,50}}?))?|(?P<b>[a-z][a-z &/-]{{2,40}}?) degree){_END}", re.I)
_IS = re.compile(r"^\s*(?:i am |i'm |im |as |for )?(?:an? )?(?:(?:recent|new|current|former|experienced|aspiring|first[- ]year|second[- ]year|third[- ]year|final[- ]year) )*(?P<r>[a-z][a-z'. &/-]{2,60}?),? (?:(?:and|who) )?(?:i |i'm )?"
                 r"(?:(?:is |am |are )?(?:looking|searching|hunting|hoping|trying|seeking)\b|want(?:s|ing)?\b|would like\b|needs?\b)(?: (?:for|to)\b)?(?: (?:find|get|break into|move into|work in|do)\b)?", re.I)
_WANTED = re.compile(r"\b(?:jobs?|internships?|grants?|funding|fellowships?|awards?|positions?|roles?|compan(?:y|ies)|start-?ups?|business(?:es)?|labs?|teams?|work|research|scientists? jobs?|employers?)\b", re.I)
_PAY = re.compile(r"(?<![\w&-])(?P<w>(?:(?:that |which )?(?:pay(?:s|ing)?|salary|salaries|making|earning|at|for|with|of|starting|a|an)\s+)*(?P<m>(?:over|above|more than|at least|from|minimum(?: of)?|min|upwards of|starting at|under|below|less than|up to|>)\s*)?(?:pay(?:ing)? )?)"
                  r"(?P<d>\$\s?)?(?P<n>\d{1,3}(?:,\d{3})+|\d{5,7}|\d{2,3}(?:\.\d{1,2})?)\s?(?P<k>k)?\+?(?: ?(?:usd|dollars))?(?P<u>\s*(?:/|per |an? )\s*(?:year|yr|hour|hr|annum)| annually| hourly)?(?: (?:or more|and up|or above))?(?![\w&-])", re.I)
# "don't have a bachelor's", "without a masters or phd", "non phd": what they lack, read before what they have, so it is never turned round (re-test 6)
_LACKS = re.compile(rf"(?<![\w&-])(?:(?:for )?(?:someone|people|anyone|those) )?(?:(?:i |we |who )?(?:don'?t|do not|didn'?t|did not|haven'?t|have not|hasn'?t|doesn'?t|aren'?t|isn'?t|never|without|w/o|lack(?:ing)?|no|non|not(?= (?:requir|need|ask|having)))(?:[ -]|(?<=non)(?=ph))(?:even )?(?:yet )?(?:(?:have|has|got|get|had|finish(?:ed|ing)?|earn(?:ed|ing)?|complet(?:e|ed|ing)|having|hold|requir(?:e|es|ing)|need(?:s|ing)?|ask(?:s|ing)? for)\s+)*(?:an? |my |any )?)"
                    rf"(?P<d>{_DEG}(?:(?:,? (?:or|nor|and) |, |/)(?:an? )?{_DEG})*|degree|college|undergrad)(?: degree)?s?(?: yet)?(?: (?:needed|required|necessary))?(?![\w&-])|(?<![\w-])(?:i )?(?:(?:dropped out(?: of)?|left|quit) (?:college|university|school)|dropped out)\b", re.I)
_CODES = re.compile(r"\b(?:R(?:01|03|15|21|33|34|35|61)|K(?:01|02|08|18|22|23|24|25|38|43|76|99)|F(?:30|31|32|33|99)|T32|T35|U01|U54|P(?:01|20|30|50)|DP[1257]|SBIR|STTR)\b", re.I)
STUDY_NAMES = tuple(pattern(t) for t in STUDIES)
_SECTOR = r"(?:bio-?tech(?:nology)?|(?:bio-?)?pharma(?:ceutical)?s?)(?: (?:and|or|/) (?:bio-?tech|pharma))?(?: (?:compan(?:y|ies)|industry|sector|firms?|start-?ups?))?"


_DEGREE_LEVELS = (("associate", r"associate"), ("bachelors", r"bachelor|b\.?\s?[sa]"), ("masters", r"master|m\.?\s?[sbpa]"))
# "jobs with an associate's degree", "BS in microbiology", "masters in public health jobs": what the person has, so what they can apply for
_DEGREE_SAID = re.compile(r"(?:\b(?:have|got|with|hold|holding|finished|completed|earned)\s+(?:just |only )?(?:an? |my )|\bfor (?:just |only )?(?:people with )?(?:an? )?|^\s*(?:an? )?|\bgrad(?:uate)? with (?:an? )?)(?P<d>associate(?:'?s)?|bachelor'?s?|master'?s?|b\.?s\.?c?|b\.?a|m\.?s\.?c?|m\.?a|m\.?p\.?h|m\.?b\.?a)\b\.?(?= (?:degree|in |jobs?|level)|\s*(?:$|[,.;?]))", re.I)
_MONTH_NAMES = "january february march april may june july august september october november december".split()
_CLOSING = re.compile(r"\b(?:(?:that |which )?(?:clos(?:e|es|ing)|due|end(?:s|ing)?)|(?:with (?:an? )?)?(?:application )?deadlines?)(?: (?:date|soon|is|are|still))*(?: (?:in|(?P<by>by|before|until|prior to)|within|on|at the end of|during))*(?: the)?(?P<end> end of(?: the)?)?"
                      rf"(?: (?P<month>{'|'.join(_MONTH_NAMES)})(?: (?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?!\d))?(?:,? (?P<year>20\d\d))?|(?: (?P<which>next|this|coming))?(?: (?P<n>\d{{1,2}}|two|three|four|six|few|couple of))? (?P<unit>days?|weeks?|months?)| (?P<soon>soon))\b", re.I)
_COUNT = {"two": 2, "three": 3, "four": 4, "six": 6, "few": 3, "couple of": 2}


def _closing(m: re.Match[str]) -> tuple[str, int]:
    if m["month"]:
        n = _MONTH_NAMES.index(m["month"].lower()) + 1
        if m["by"] and m["end"]:   # "by the end of march": all of March
            return f"before {(int(m['year']) + (n == 12) if m['year'] else '')}".strip(), n % 12 * 100 + 101
        if m["by"]:   # "before march 1": every day until then
            return f"before {m['year'] or ''}".strip(), n * 100 + int(m["day"] or 1)
        return f"month {m['year'] or ''}".strip(), n
    if m["soon"]:
        return "days", 30
    n = _COUNT.get((m["n"] or "").lower()) or int(m["n"] or 1)
    return "days", min(365, n * (1 if m["unit"].lower().startswith("day") else 7 if m["unit"].lower().startswith("week") else 31))


def _yearly_pay(m: re.Match[str]) -> int:
    """US dollars a year, or 0 when the number is no pay: it needs a dollar sign, a "k", an hour or a year, or a word for pay before it."""
    unit = (m["u"] or "").lower()
    plain = m["m"] and float(m["n"].replace(",", "")) >= 20_000   # "over 90000": no sum of anything else is asked for like that
    if not (m["d"] or m["k"] or unit or plain or re.search(r"pay|salar|earn|making", m["w"], re.I)):
        return 0
    if m["n"] in ("401", "403"):   # a pension plan
        return 0
    amount = float(m["n"].replace(",", "")) * (1000 if m["k"] else 1)
    if "h" in unit and "year" not in unit or not unit and amount < 200:
        amount *= 2080
    return int(amount) if 10_000 <= amount <= 2_000_000 else 0


_SMALL_CODES = "ma|ca|tx|ny|nj|pa|nc|sc|va|wa|il|fl|ga|mn|wi|ct|ri|nh|az|ut|nv|tn|ky|ks|ia|nm|ar|mt|nd|sd|vt|wv|wy|ak|md|mi|mo"   # not the ones that are words: in, or, me, hi, ok, oh, id, la, de, al, co


def _with_state(rest: str, filters: dict[str, set[str]]) -> str:
    """"cambridge ma", "austin tx": the two small letters after a town are its state (re-test 3)."""
    m = re.search(rf"\|\s*,?\s*({_SMALL_CODES}|co|oh|id|la|de|al)\b(?=\s*(?:$|[|,.;?!]|\w))", rest)
    if not m:
        return rest
    filters.setdefault("state", set()).add(m[1].upper())
    return rest[:m.start()] + " | " + rest[m.end():]


def _not_a_subject(subject: str) -> str:
    return f"\u201c{subject.strip()}\u201d is not a subject we can search by yet, so it was not used. Check which subjects each posting takes."


def region_note(place: str) -> str:
    return f"{place} here means postings that name {', '.join(c.split(',')[0] for c in REGIONS[place][:5])} or another city there." if place in REGIONS else ""


def read(text: str, places: Collection[str] = ()) -> Read:
    rest = " " + " ".join(str(text or "")[:MAX_CHARS].replace("\u2019", "'").split()) + " "
    filters: dict[str, set[str]] = {}
    prefer: list[str] = []
    notes: list[str] = []
    not_state: list[str] = []

    def take(rule: str, flags: int = re.I) -> re.Match[str] | None:
        nonlocal rest
        found = re.search(rf"(?<![\w&-])(?:{rule})(?![\w&-])", rest, flags)
        if found:
            rest = rest[:found.start()] + " | " + rest[found.end():]
        return found

    said_of_self, takes, own, closing = [], "", [], ("", 0)
    to_industry = bool(re.search(r"\b(?:to|into|in) (?:the )?(?:industry|private sector)\b|\bindustry (?:jobs?|roles?|positions?|scientist|work|career)|\b(?:want|wants|looking for|leaving academia|seeking) (?:an? )?industry\b|\bleav(?:e|ing) academia\b", rest, re.I))
    held = _DEGREE_SAID.search(_LACKS.sub(" | ", rest))
    if held:
        takes = next(level for level, rule in _DEGREE_LEVELS if re.match(rule, held["d"], re.I))
    for m in list(_CLOSING.finditer(rest))[:1]:
        closing = _closing(m)
        if closing[0]:
            rest = rest[:m.start()] + " | " + rest[m.end():]
    gap = [take(r"(?:for |during |in )?(?:my |an? )?gap[- ]year"), take(r"(?:before|between|prior to) (?:(?:i|my|the|a) )?(?:(?:go|apply|start\w*|college|undergrad) )?(?:(?:to|and) )?(?:med|medical|grad|graduate|vet|dental|pharmacy|pa) school")]
    if any(gap):   # a year of work after a first degree
        filters.setdefault("career", set()).add("entry")
        filters.setdefault("type", set(_JOBS))
    if take(r"(?:i |we )?(?:no|not|don'?t|dont|do not|without|never)(?: (?:need(?:ing)?|require|requiring|want))? (?:an? |any |for )?(?:(?:work |h-?1b )?visas?(?: sponsor(?:ship|ed)?)?|sponsorship)(?: (?:is )?(?:needed|required|necessary))?"):
        notes.append("Not needing a visa rules nothing out, so it was not used.")
    lacking = _LACKS.search(rest)
    if lacking:
        rest = rest[:lacking.start()] + " | " + rest[lacking.end():]
        said = (lacking["d"] or "college").lower()
        if re.search(r"associate|bachelor|\bb\.?\s?[sa]|degree$|college|undergrad", said) and said != "doctoral degree":
            lacks = "bachelors"
        elif re.search(r"master|\bm\.?\s?[sabpe]", said):
            lacks, takes = "masters", "bachelors"
        else:
            lacks = "phd"
    else:
        lacks = ""
    no_phd = bool(take(_NO_PHD)) or lacks == "phd"   # before what they say they have: "i dont have a degree but want ..." is not a description to set aside
    no_degree = bool(take(r"(?:i |we )?(?:don'?t|do not|didn'?t|never|dont|didnt) (?:have|finish|finished|get|got) (?:an? |my |any )?(?:college |university )?(?:degree|college)|(?:with )?(?:no|without an?) (?:college |university |bachelor'?s? )?degree(?: (?:is )?(?:needed|required|necessary))?|high school diploma(?: only)?")) or lacks == "bachelors"
    if no_degree and lacks:
        takes = ""
    subject_said = re.match(rf"\.? (?:degree )?in (?P<s>[a-z][a-z &/-]{{2,40}}?)(?:{_END}|(?= (?:jobs?|internships?|roles?|positions?|work)\b))", rest[rest.find(held["d"]) + len(held["d"]):], re.I) if held and held["d"] in rest else None
    if subject_said and not re.search(r"\bin " + _SMALL_CODES.join(("(?:", ")$")), " in " + subject_said["s"], re.I) and not any(rule.search(subject_said["s"]) for rule in STUDY_NAMES):
        got = read(subject_said["s"], places)
        if not (got.about or got.place or got.filters or got.sector):   # "BA in history": said, and never a word every posting has to say (re-test 6)
            rest = rest.replace(subject_said["s"], " | ", 1)
            notes.append(_not_a_subject(subject_said["s"]))
    for m in list(_HAS.finditer(rest)):
        said_of_self.append((m["a"] or m["b"] or m["c"] or "", m[0].strip()))
        rest = rest[:m.start()] + " | ".ljust(len(m[0]))[:max(3, len(m[0]))] + rest[m.end():]
    who = _IS.match(rest)
    if who and not _WANTED.search(who["r"]):
        said_of_self.append((who["r"], who["r"].strip()))
        rest = f" {' '.join(w[0] for rule, _ in _CAREER for w in re.finditer(rf'(?<![A-Za-z-])(?:{rule})(?![A-Za-z-])', who['r'], re.I))} | {rest[who.end():]}"   # "PhD student": the level still counts
    pay = 0
    for m in _PAY.finditer(rest):
        pay = _yearly_pay(m)
        if pay:
            if re.search(r"under|below|less|up to", m["w"], re.I):
                notes.append(f"\u201c{m[0].strip()}\u201d was not used: only the least pay can be asked for.")
                pay = 0
            elif "h" in (m["u"] or "") and "year" not in (m["u"] or ""):
                notes.append(f"${m['n']} an hour is about ${pay:,} a year, full time.")
            rest = rest[:m.start()] + " | " + rest[m.end():]
            break
    not_covered = [words for rule, words in _NOT_COVERED if take(rule)]
    for rule, value in _WORK:
        found = take(rule)
        if found:
            near = _PREFER.search(rest[max(0, found.start() - 30):found.start()] + " " + rest[found.start():found.start() + 24])
            if near:
                prefer.append(value)
            else:
                filters.setdefault("work", set()).add(value)
    unasked = take(_NOT_NEEDED)
    if unasked and re.search(r"\b(?:no|without|zero|little)\b.*\bexperience\b|\bexperience not\b", unasked[0], re.I):   # "a lab job with no experience" is one for starting out
        filters.setdefault("career", set()).add("entry")
    elif unasked:
        notes.append(f"\u201c{unasked[0].strip()}\u201d was not used: read what each posting asks for.")
    take(_ON_THE_WAY)
    visa = bool(take(_VISA))
    doctor = next((kind for rule, kind in _DOCTOR_JOBS if take(rule)), "")
    paid = bool(take(r"(?:exclude|no|not|without) unpaid(?: \w+)?|paid|funded|with (?:a )?(?:salary|stipend|pay)"))
    if take(r"(?:that |which )?(?:i can|i could|i may) apply (?:for|to)(?: myself)?|(?:open to|for) (?:an? |one |single )?(?:individuals?|person|people)|as an individual"):
        filters["applicant"] = {"individual"}
    left = _RULED_OUT.search(rest)
    if left:   # said, never turned round: "not in California" must not become "in California"
        rest = rest[:left.start()] + " | " + rest[left.end():]
        state = next((code for code, name in STATES.items() if name.lower() == left[1].strip().lower()), "")
        if state:
            not_state.append(state)
        else:
            notes.append(f"Only a US state can be left out so far, so \u201c{left[0].strip()}\u201d was not used.")
    first = ""
    if take(_SMALL_BUSINESS) or re.search(r"\b(?:funding|grants?|awards?|money)\b", rest, re.I) and take(_COMPANY):
        first = "sbir"
        filters["applicant"], filters["type"] = {"small_business"}, set(FUNDING_TYPES)
    for rule, value in _CAREER:
        if take(rule):
            filters.setdefault("career", set()).add(value)
    if to_industry and not re.search(r"\bintern", str(text), re.I) and re.search(r"post-?doc|ph\.?d|doctoral|academi", str(text), re.I):   # "I'm a postdoc and want to move to industry": the jobs, not another postdoc
        filters.pop("career", None)
        filters["type"] = {"research_position"}
        take(r"(?:industry )?(?:jobs?|roles?|positions?)")
    # "LA" is the city wherever it stands, but for "New Orleans, LA", "baton rouge la" and names that start with it
    if not re.search(r"\b(?:louisiana|new orleans|baton rouge|lafayette|shreveport|metairie|houma|monroe|lake charles)\b", rest, re.I):
        rest = re.sub(r"(?<=, )la\b(?=\s*(?:$|[|.;?!]|jobs?\b))", "los angeles", rest)
        rest = re.sub(r"(?i)(?<![\w,&'-] )(?<![\w&'-])la(?![\w&'-])(?! (?:jolla|crosse|habra|mesa|quinta|roche|mirada|puente|verne|nina|niña)\b)|(?<=[a-z0-9] )(?<!\bde )(?<!\ba )\bla\b(?![\w&'-])(?! (?:jolla|crosse|habra|mesa|quinta|roche|mirada|puente|verne|nina|niña)\b)", "los angeles", rest)
    # a region, or a city when a posting is really there; longest first, so "New York" the state is not cut out of a city
    place = next((name for rule, name in _REGION_WORDS if take(rule)), "")
    if place:
        notes += [region_note(place)] if region_note(place) else []
        rest = _with_state(rest, filters)
    else:
        place = next((p for p in sorted(places, key=len, reverse=True) if p not in COUNTRIES and take(re.escape(p))), "")
        rest = _with_state(rest, filters) if place else rest
    small = re.search(rf"\bin ({_SMALL_CODES})\b(?=\s*(?:$|[|,.;?!]|\w))", rest)   # "jobs in tx"
    if small:
        filters.setdefault("state", set()).add(small[1].upper())
        rest = rest[:small.start()] + " | " + rest[small.end():]
    if take(r"(?:jobs? )?(?:near(?:by| me| to me)?|close to (?:me|home)|around (?:me|here)|in my (?:area|city|town))(?= *(?:$|[|,.;?!]))"):
        notes.append("Solwise does not know where you are, so \u201cnear me\u201d was not used. Type a city or a state.")
    if not place:
        town = next((t for t in sorted(TOWNS, key=len, reverse=True) if t not in ("mobile", "norman", "logan", "lincoln", "aurora", "madison", "davis", "mesa", "reno", "manchester") or re.search(rf"\b(?:in|near) {t}\b", rest, re.I)
                     if take(re.escape(t))), "")
        if town:
            place = town.title()
            rest = _with_state(rest, filters)
    for rule, name, flags in _COUNTRY_WORDS:   # "London, UK": the city says it already
        if take(rule, flags) and not place:
            place = name
    for code, name in sorted(STATES.items(), key=lambda s: -len(s[1])):
        # "MD" is a degree here unless it follows "in" or a city's comma
        if take(re.escape(name)) or take(rf"(?:(?<=\bin )|(?<=, )|(?<=\| )){code}(?! in\b)" + (rf"|{code}(?=\s*(?:$|jobs?\b))" if code != "MD" else "") if code in ("MD", "MS", "MA", "CT", "PA", "AL", "ID", "LA") else code, 0) and code not in ("IN", "OR", "ME", "HI", "OK", "OH"):
            filters.setdefault("state", set()).add(code)
    sector = ""
    if not re.search(r"\b(?:grants?|funding|awards?|fellowships?|money)\b", rest, re.I) and not first and take(_SECTOR):
        sector = "biotech"
    about: list[tuple[int, str]] = []
    named: list[tuple[str, str]] = []
    keys = [(t.key, pattern(t).pattern, 0 if t.exact else re.I) for t in TERMS]
    for key, rule, flags in sorted(keys, key=lambda k: -len(k[1])):
        while True:
            found = re.search(rule, rest, flags)
            if not found:
                break
            narrow = _narrower(found[0], key)
            if narrow and (key, narrow) not in named:
                named.append((key, narrow))   # "malaria or HIV": two narrow words of one field, and either will do
            if key == "ml_methods":   # the field "AI and machine learning" already says it
                key = "machine_learning"
            if key not in [a for _, a in about]:
                about.append((found.start(), key))
            rest = rest[:found.start()] + " | ".ljust(found.end() - found.start())[:max(3, found.end() - found.start())] + rest[found.end():]
    for alias, key in sorted(_ALIASES.items(), key=lambda a: -len(a[0])):
        if key in {t.key for t in TERMS}:
            at = re.search(rf"(?<![\w&-]){re.escape(alias)}(?![\w&-])", rest, re.I)
            if at:
                rest = rest[:at.start()] + " | " + rest[at.end():]
                if key not in [a for _, a in about]:
                    about.append((at.start(), key))
    rest = re.sub(r"\|\s*(?:['\u2019]s\s+)?(?:biology|biologies|disease|diseases|disorders?)\b", "|", rest, flags=re.I)   # "cancer biology" is the field cancer, said in full
    for rule, values in _TYPE:
        if take(rule):
            filters.setdefault("type", set()).update(values)
            break
    if "type" not in filters and "faculty" in filters.get("career", ()):
        filters["type"] = set(FUNDING_TYPES)   # these are awards for new faculty; no university posts its faculty jobs here
    if "type" not in filters and _CODES.search(str(text)):   # "R01 cancer immunotherapy" is after money, never a job
        filters["type"] = set(FUNDING_TYPES)
    if "type" not in filters and re.search(r"\bwho funds\b|\bfunders?\b", str(text), re.I):
        filters["type"] = set(FUNDING_TYPES)
        rest = re.sub(r"\b(?:who|funds|funders?)\b", " ", rest, flags=re.I)
    if "type" not in filters and re.search(r"\bwork(?:ing)? (?:in|at|for)\b|\bhiring\b", str(text), re.I):
        filters["type"] = set(_JOBS)
    if doctor and set(filters.get("type", ())) & FUNDING_TYPES:   # what clinicians are given is an award as often as a grant
        filters["type"] = set(FUNDING_TYPES)
    if "type" not in filters and (sector or pay):
        filters["type"] = set(_JOBS)
    if "type" not in filters and doctor:   # "K08 for dentists" is an award, whatever the word job
        filters["type"] = set(FUNDING_TYPES) if re.search(r"\b[A-Z]\d\d\b|\bawards?\b|\bfunding\b", str(text)) else set(_JOBS)
    if "type" not in filters and _ROLE.search(wanted(str(text))):   # the role can be inside a subject: "medicinal chemist", "software engineer"
        filters["type"] = set(_JOBS)
    org = ""
    if set(filters.get("type", ())) & FUNDING_TYPES or not filters.get("type"):
        org = next((name for short, name in _FUNDERS.items() if re.search(rf"(?<![\w&-]){short}(?![\w&-])", rest) and take(short, 0)), "")
    rest = _PREFER.sub(" ", rest)
    either = len(about) > 1 and bool(re.search(r"\bor\b", str(text), re.I)) and not re.search(r"\band\b", str(text), re.I)
    words = [w for w in re.findall(r"[^\W_][\w'+.-]*", rest.lower()) if w.strip("'.-") not in _STOP | _LOOSE and len(w) > 1]
    for m in re.finditer(r"\b(data|food|health|life|plant|animal|soil|forensic|material|materials|environmental|exercise|earth|marine|political|social) sciences?\b", rest.lower()):   # one subject in two words; "science" alone says nothing
        words = [w for w in words if w != m[1]] + [m[1], "science"]
    if said_of_self and not doctor and not about and not words:   # "I am a pharmacist wanting to work in industry": posts for one (re-test 6)
        doctor = next((kind for rule, kind in _DOCTOR_JOBS if re.fullmatch(rf"(?:[a-z]+ )?(?:{rule})", said_of_self[0][0].strip(), re.I)), "")
    if said_of_self:   # what they are is used only when they say nothing else of what they want
        named_there = [x for subject, _ in said_of_self if subject for x in (read(subject),)]
        whole = next((m[0].lower() for subject, _ in said_of_self for rule in STUDY_NAMES if (m := rule.search(subject)) and " " in m[0]), "")   # "data science" is one subject; alone, "science" says nothing
        if not about and not any(rule.search(" ".join(words)) for rule in STUDY_NAMES):   # "PhD student in neuroscience looking for a summer internship" says no other field
            words += [w for w in whole.split() if w not in words] if not any(got.about for got in named_there) else []
            for got in named_there:
                about += [(n, k) for n, k in enumerate(got.about)]
                own += got.about
                named += [tuple(x.split(":", 1)) for x in got.named]
                about += [(9, "biotechnology")] if got.sector and not sector else []
                own += ("biotechnology",) if got.sector and not sector else ()
                words += [w for w in got.words.split() if w not in words and (any(rule.search(w) for rule in STUDY_NAMES) or w == "nurse")]   # a teacher who wants a lab job is not after teaching
        elif any(got.about or got.words for got in named_there):
            notes.append(f"\u201c{said_of_self[0][1]}\u201d is about you, so it was not searched for. Résumé matching uses it.")
        if "type" not in filters:
            filters["type"] = set(_JOBS)
        for (subject, _), got in zip([x for x in said_of_self if x[0]], named_there):   # said, never dropped in silence (re-test 6)
            if re.search(r"degree|\bin |studied", said_of_self[0][1], re.I) and not got.about and not got.sector and not any(rule.search(subject) for rule in STUDY_NAMES):
                notes += [n for n in [_not_a_subject(subject)] if n not in notes]
    if takes:   # the degree they have is a limit of its own by now
        words = [w for w in words if not re.fullmatch(r"(?:master|bachelor|associate)'?s?|bs|ba|ms|ma|msc|bsc|mph|mba|meng|degree", w)]
    season = [w for w in words if re.fullmatch(r"summer|winter|spring|fall|autumn|20[23]\d", w)]
    if season and len(words) >= len(season) and (about or place or filters):   # few postings say it, so it orders the list and never empties it
        words = [w for w in words if w not in season]
        notes.append(f"\u201c{' '.join(season)}\u201d puts the ones that say it first. Many do not say when they start.")
    if re.search(r"\bhigh[- ]school(?:er)?s?\b", str(text), re.I) and not no_degree:
        notes.append("\u201cHigh school\u201d was not used: almost everything here is for college students and up.")
    title = _TITLE.search(wanted(str(text))) if not about and not org and filters.get("type") == set(_JOBS) else None
    if title and takes == "associate" and title[0].strip().lower().startswith("associate"):   # their degree, not a job title
        title = None
    if title and (not words or " " in title[0].strip()):   # "lab technician": the job title is what was said, so it is what every result has to say
        words = [*(w for w in re.findall(r"[^\W_]+", title[0].lower())), *words]
    if re.search(r"\bgraduate research fellowships?\b|\bgrfp\b", str(text), re.I) and not re.search(r"\bnasa\b", str(text), re.I):
        notes.append("NSF's Graduate Research Fellowship is not in this list. NSF takes applications for it on its own site.")
    if "part-time" in words or re.search(r"\bpart time\b", rest, re.I):
        words = [w for w in words if w not in ("part-time", "part", "time")]
        notes.append("\u201cPart-time\u201d was not used: few postings say whether they are.")
    return Read(tuple(k for _, k in sorted(about)), {f: tuple(sorted(v)) for f, v in filters.items()}, tuple(prefer), paid, no_phd, place,
                "" if either else " ".join(dict.fromkeys(words))[:120], tuple(not_covered), tuple(notes), tuple(f"{k}:{w}" for k, w in named if k in [a for _, a in about]), either, tuple(not_state), no_degree, "", takes, tuple(own), closing, pay, sector, doctor, visa, org, first)
