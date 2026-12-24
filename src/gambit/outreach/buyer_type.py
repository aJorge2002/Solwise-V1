"""Is this business the kind of buyer the owner asked for? (2026-12-21, owner decision)

The map says what a business is, and is sometimes wrong: an interior design showroom listed as a consultant, a sign shop
as an advertising agency. The business's own name, home page title and first headings settle it. Confirmed, it counts as a
lead labelled "the kind of buyer you asked for" even when no need for the offer was seen. Not confirmed, it is shown as a
weaker match and never counted, unless there is real proof of fit or the owner approves it."""

from __future__ import annotations

import re
from typing import Any

from gambit.outreach.buyer_recommend import categories

HEADINGS = 4       # the first headings of the home page; further down they name services, clients and posts
TEXT_LIMIT = 160

# What such a business calls itself. Each word is matched from its start ("roof" finds "roofing"); a trailing "." means
# the whole word only ("bar." does not find "barber").
_WORDS: dict[str, str] = {
    "dental_offices": "dental dentist orthodont endodont periodont smiles.",
    "medical_practices": "medical clinic doctor physician health. healthcare medicine pediatric dermatolog cardiolog orthop surg "
                         "urgent.care family.practice wellness",
    "physical_therapy": "physical.therap physiotherap rehab pt. chiropract",
    "veterinary_clinics": "veterinar vet. vets. animal.hospital animal.clinic pet.hospital",
    "pharmacies": "pharmac drugstore drugs. rx. apothecar",
    "law_firms": "law. lawyer attorney legal litigation esq. llp.",
    "accounting_firms": "accounting accountant cpa. cpas. tax. taxes. bookkeep payroll",
    "insurance_agencies": "insurance insure",
    "real_estate_agencies": "real.estate realt estate.agent homes.for.sale properties. broker",
    "property_managers": "property.manag plaza.management building.management apartment.management properties. rental landlord hoa. leasing facility.manag",
    "financial_advisors": "financial wealth investment retirement advisor adviser finance.",
    "architects": "architect",
    "it_companies": "software technolog tech. computer cyber managed.service managed.it it.support it.services it.solutions data. "
                    "cloud. digital. saas. web.",
    "marketing_agencies": "marketing advertis ad.agency creative.agency branding public.relations pr. media.agency "
                          "digital.agency creative.studio design.studio design.agency social.media web.design seo.",
    "hvac_contractors": "hvac. heating cooling air.condition furnace",
    "plumbing_companies": "plumb rooter drain sewer slab.leak backflow water.heater",
    "electricians": "electric",
    "roofers": "roof",
    "builders": "builder construction contractor homes. remodel building.",
    "landscapers": "landscap lawn garden tree. trees. irrigation",
    "auto_repair": "auto. automotive mechanic garage car.repair collision transmission brake body.shop motors.",
    "car_dealers": "dealer motors. auto. autos. cars. ford. toyota. honda. chevrolet. nissan. used.car automotive",
    "car_washes": "car.wash carwash auto.wash detailing auto.spa",
    "beauty_salons": "salon hair barber beauty nail. nails. lash brow stylist balayage",
    "spas": "spa. spas. massage bodywork medspa",
    "fitness_studios": "gym. gyms. fitness yoga pilates crossfit training. athletic sport workout",
    "restaurants": "restaurant grill kitchen. pizz diner. dining taco sushi bistro eatery cuisine bbq. barbecue burger steakhouse "
                   "cantina menu. noodle cafe. taqueria food. seafood chicken",
    "cafes": "cafe. cafes. coffee espresso tea. roaster",
    "bars": "bar. bars. pub. pubs. tavern saloon lounge taproom nightclub brewpub",
    "event_venues": "venue wedding event. events. banquet ballroom conference.center hall.",
    "independent_retailers": "retail shop. shops. store. stores. boutique cloth apparel fashion gift furnitur hardware jewel book. books. "
                             "bookstore florist flower floral",
    "grocery_stores": "grocer. grocery groceries supermarket market. foods. convenience mart. deli.",
    "self_storage": "storage",
    "funeral_homes": "funeral mortuar cremat memorial",
    "hotels": "hotel motel inn. inns. resort lodge suites. bed.and.breakfast hospitality",
    "warehouses": "warehous distribution fulfillment storage logistic",
    "manufacturers": "manufactur fabricat factory machining industries. mfg. made.in. maker usa.made american.made "
                     "stamping injection.mold metalwork ironwork",
    "nonprofits": "nonprofit non.profit charit foundation. association ngo. donate. volunteer mission. society. council. alliance.",
    "places_of_worship": "church iglesia templo capilla ministr congregation temple mosque synagogue chapel parish worship cathedral islamic masjid",
    "schools": "school. schools. academy elementary isd. prep. montessori",
    "colleges": "college universit",
    "childcare": "childcare child.care daycare day.care preschool kindergarten early.learning montessori child.development",
    "libraries": "librar",
    "government_offices": "city.of county. town.of village.of department government state.of township city.hall municipal",
    "senior_living": "senior assisted.living nursing retirement memory.care care.home skilled.nursing elder",
    "hospitals": "hospital medical.center health.system health.",
    "optometrists": "optomet optic eye. eyecare vision. eyewear eyes.",
    "mental_health": "therap counsel psycholog mental.health psychiatr behavioral",
    "pet_businesses": "pet. pets. dog. dogs. groom kennel cat. cats. animal boarding",
    "bakeries": "baker bake. pastr cake bread donut doughnut",
    "breweries_wineries": "brew winer. winery wineries vineyard distiller cellar wine. taproom cider",
    "coworking": "cowork co.working shared.office office.space workspace",
    "banks": "bank. banking banks. credit.union savings",
    "staffing_agencies": "staffing recruit employment personnel talent. temp. workforce",
    "consultancies": "consult advisor. advisory strategy. strategies.",
    "engineering_firms": "engineer",
    "travel_agencies": "travel tour. tours. cruise vacation",
    "print_shops": "print copy. copies.",
    "auto_parts": "tire. tires. auto.part parts. wheel",
    "gas_stations": "gas. fuel petrol station.",
    "laundries": "laundr laundromat dry.clean cleaners.",
    "music_dance_schools": "music dance ballet art.school piano guitar",
    "tutoring_centers": "tutor language learning driving.school test.prep math.",
    "sports_clubs": "golf country.club club. marina tennis sport swim",
    "community_centers": "community.center community.centre youth senior.center social.service center.",
    "arts_venues": "theater theatre cinema movie arts. performing playhouse",
    "electronics_stores": "electronic phone computer mobile. wireless cell. repair.",
    "home_stores": "garden hardware nursery home.improvement lumber plants.",
    "specialty_trades": "carpent paint tile. tiles. tiling handyman locksmith plaster glass drywall woodwork cabinet trades "
                        "cleaning cleaner pest. fence fencing garage.door window pool. pools. pressure.wash insulation masonry concrete floor "
                        "carpet restoration appliance excavat demolition weld chimney siding paving foundation.repair",
    "logistics_companies": "logistic courier delivery freight moving. movers. mover. trucking transport shipping",
    "car_rentals": "rental rent.a rent. rentals.",
    "photo_studios": "photo portrait",
    "telecom_companies": "telecom internet. broadband fiber wireless communications.",
    "media_publishers": "news publish press. magazine times. gazette tribune herald media.",
    "research_institutes": "research institute",
    "apartment_communities": "apartment condo residences. lofts. living. townhom homeowners.association villas.",
    "retail_chains": "mall. shopping department.store outlet",
}


def _pattern(words: str) -> re.Pattern[str]:
    def one(word: str) -> str:
        whole, body = word.endswith("."), word.rstrip(".")
        return re.escape(body).replace(r"\.", r"[\s\-]+") + (r"\b" if whole else "")
    return re.compile(r"\b(?:" + "|".join(one(w) for w in words.split()) + ")", re.I)


_PATTERNS = {key: _pattern(words) for key, words in _WORDS.items()}


# "We help property managers", "software for dental offices": the business serves that kind, it is not one (2026-12-21)
_SERVES = re.compile(r"\b(?:for|helps?|helping|serves?|serving|supports?|supporting|partners? (?:with|to|of)|supplier to|work with)\s+"
                     r"(?:[\w&'-]+,?\s+){0,3}$", re.I)


# 2026-12-21 (owner: "Fix supply stores"): "Texas Roofing Supply" sells to roofers and is not one. Only for the types that
# do work and buy supplies; a hardware store or a manufacturer sells goods by trade. "Roofing & Supply" and "Pool Supply
# & Service" do both, so they still count.
_BUYS_SUPPLIES = frozenset("""hvac_contractors plumbing_companies electricians roofers builders landscapers specialty_trades
dental_offices medical_practices physical_therapy veterinary_clinics optometrists auto_repair car_washes beauty_salons spas
fitness_studios restaurants bars hotels schools childcare places_of_worship funeral_homes laundries photo_studios""".split())
_STOP = r"(?!(?:and|or|with|using|for|of|in|by|our|the|your|to|from|on|at|as|is|are)\b)"
# The words between are split by a required separator and matched whole (++), and only NEAR characters are read on each side,
# so a long or odd title costs nothing (a first version took seconds on 400 characters).
NEAR = 120
_BETWEEN = r"(?:\s*+,?\s*+(?:&|/|and\b)\s*+|,\s*+|\s++)"
_SELLER_AFTER = re.compile(rf"^[\w'’]*+(?:{_BETWEEN}{_STOP}[\w.'’-]++){{0,3}}?\s++(?:suppl(?:y|ies|iers?)|wholesale(?:rs?)?|"
                           r"distribut(?:ors?|ing|ion)|materials?|equipment|products|parts|manufactur(?:ing|ers?))\b", re.I)
_SELLER_BEFORE = re.compile(rf"\b(?:wholesale(?:rs?)?|(?:suppliers?|distributors?|manufacturers?)\s+(?:of|for))\s+(?:{_STOP}[\w-]+\s+){{0,2}}$", re.I)
_SELLER_NAME = re.compile(r"(?<!&)(?<!& )(?<!\band )\b(?:suppl(?:y|ies|iers?)|wholesale(?:rs?)?|distribut(?:ors?|ing))\b", re.I)
_WORK = re.compile(r"(?<!full )(?<!full-)(?<!self )(?<!self-)(?<!customer )\b(?:services?|repairs?|install\w*|replacement|"
                   r"contractor|clinic|hospital|restoration|barbershop)\b", re.I)


# 2026-12-23 (independent test): the word is there and the business is something else. "Rooftop Grill" is no roofer, "Son in Law Deli" no
# law firm, "Church Street Pizza" no church and a "Vets Center" is for veterans. Such a word is passed over; another may still confirm.
_ABOUT_THEM = frozenset("law_firms accounting_firms insurance_agencies real_estate_agencies property_managers pharmacies cafes".split()) | _BUYS_SUPPLIES
_SOLD_TO_THEM = re.compile(r"^\w*(?:\s+\w+)?\s+(?:leads?|search|finder|locator|referrals?|marketing|software|apps?|billing|coding|staffing|jobs|careers|associations?|guild|magazine|news|directory|labs?|laborator(?:y|ies)|"
                           r"school|academy|college|institute|consult(?:ants?|ing)|transcription|financing|seo|websites?|web design)\b", re.I)
_ADDRESS = re.compile(r"^\w*\s+(?:street|st\b|road|rd\b|avenue|ave\b|lane|ln\b|boulevard|blvd|drive|dr\b(?!\.? [A-Z])|square|alley)", re.I)
_OTHER_AFTER = {"roofers": r"^(?:top|line)|^s?\s+(?:racks?|box(?:es)?|deck|garden|lounge|bar|grill|cafe|top)\b", "law_firms": r"^\s+enforcement\b", "veterinary_clinics": r"^\s+(?:hall|coalition|memorial)\b",
                "medical_practices": r"^\s+(?:foods?|clubs?|insurance|stores?|supplements?)\b", "insurance_agencies": r"^\s+(?:claims?|accepted|welcome|billing|work|approved|repairs?|plans?|information|forms?)\b"}
_OTHER_BEFORE = {"law_firms": r"\bin[- ]$", "schools": r"\b(?:old|driving|beauty|barber|cooking)[- ]$", "insurance_agencies": r"\b(?:accept\w*|most|all|major|your|dental|health|medical|vision|bill|of) $",
                 "property_managers": r"\b(?:party|car|truck|tent|equipment|tool|van|bike|boat|linen|tuxedo|table|chair|event|trailer|scooter|ski|kayak|dress|costume|furniture)[ -]$"}
_OTHER = {side: {k: re.compile(v, re.I) for k, v in rules.items()} for side, rules in (("after", _OTHER_AFTER), ("before", _OTHER_BEFORE))}
_OTHER["after"]["breweries_wineries"] = re.compile(r"^er\b", re.I)   # Brewer is a surname
# A union, a guild or a booster club is made of such businesses, or named after one, and is not one
_A_GROUP = re.compile(r"\blocal (?:no\.? ?|#)?\d{1,5}\b|\b(?:unions?|brotherhood|guild|alliance|chamber of commerce|federation|boosters?|association of|council of)\b", re.I)
_GROUPS = frozenset("nonprofits community_centers places_of_worship banks government_offices".split())
_FIXES_THINGS = re.compile(r"\b(?:equipment|machines?|appliances?) (?:repairs?|services?|installation|maintenance)\b", re.I)   # "Pool Supply & Service" does both; "Fitness Equipment Repair" is no gym
_CLEANS = re.compile(r"\b(?:janitorial|cleaning|cleaners|maids?|landscap\w*|painting|plumbing|roofing|hvac|electric|pest)\b", re.I)
_LISTING = re.compile(r"^find an? \w+|\b(?:browse|search|compare|view|see all) (?:all |over |our )?\d[\d,]*\+? \w+|\bcompare \d+\b|^(?:the )?(?:top|best) \d+\b|^(?:the )?\d+ best\b|^(?:the )?(?:top|best)(?: [\w&'-]+){0,3} (?:dentists|lawyers|attorneys|doctors|plumbers|roofers|contractors|restaurants|salons|electricians|accountants|agencies|companies|shops|stores|places|cafes|bars|gyms|spas|hotels|venues|clinics|schools|vets) (?:in|near|around)\b|\b(?:claim|add) your (?:free )?(?:listing|business)\b|\bbusiness directory\b", re.I)
_CHAIN = re.compile(r"\b(?:[5-9]\d|\d{3,}|\d,\d{3})\+? (?:locations|stores|restaurants|franchises|branches)\b(?! (?:managed|served|cleaned|serviced))", re.I)


# A business is what its name ends with: "Hotel Linen Direct" sells linen, "Cafe Racer Cycles" motorcycles, "Bar Exam Prep" a course.
# So after the type's word only words that add nothing may follow, up to the next part of the name ("|", ",", "&", "in Fresno").
# A name that ends otherwise is not turned away: it is held until its owner has looked (second independent test, 2026-12-23).
_PART_ENDS = re.compile(r"\s*(?:[|\u2013\u2014:,.;(\u2022!?/+]|&| - |\b(?:and|in|at|of|near|serving|since|by|with|on|from|that|who|where|is|for)\b)", re.I)
_ADDS_NOTHING = frozenset("""s company companies co corp corporation inc llc llp pllc pc pa ltd group firm firms office offices center centre centers clinic clinics practice practices hospital care services service
shop shops store stores house studio studios associates associate partners team pros pro professionals professional specialists specialist experts expert space spaces station stations club clubs course courses community communities communitie hoas unit units agency agencies agent agents broker brokers advisor advisors adviser advisers provider providers facility facilities organization organizations salon salons businesses business solutions works contractors contractor department family
arts art health wellness medicine surgery repair repairs installation maintenance replacement management managers manager kitchen bar grill eatery room rooms place parlor lounge district academy
residential commercial local home homes online welcome example test usa america california the a an your our""".split())


_DONE_TO = re.compile(r"\b(?:we|i) (?!are\b)\w+ (?:\w+ ){0,3}$", re.I)
_NAMED_FIRST = re.compile(r"\W*(?:cl[i\u00ed]nica|consultorio|dentista|taquer[i\u00ed]a|restaurante|panader[i\u00ed]a|peluquer[i\u00ed]a|iglesia|escuela|trattoria|ristorante) ", re.I)   # these stand first: "Taqueria El Nopal"


def _ends_there(key: str, after: str, places: frozenset[str]) -> bool:
    after = re.sub(r"^[\w'\u2019]*", "", after)   # the rest of the word itself: "roof" finds "roofing"
    cut = _PART_ENDS.search(after)
    tail = after[:cut.start()] if cut else after
    left = [w for w in re.findall(r"[^\W\d_]+", tail.lower()) if w not in _ADDS_NOTHING and w not in places and not _PATTERNS[key].match(w)]
    return not left


def _something_else(key: str, name: str, before: str, after: str) -> bool:
    return bool(_ADDRESS.search(after) or key not in ("insurance_agencies", "real_estate_agencies", "logistics_companies", "banks") and re.match(r"\w*\s+brokers?\b", after, re.I) or key in _ABOUT_THEM and _SOLD_TO_THEM.search(after) or key in _OTHER["after"] and _OTHER["after"][key].search(after)
                or key in _OTHER["before"] and _OTHER["before"][key].search(before) or key == "property_managers" and _CLEANS.search(name))


def not_one_business(pages: list[Any]) -> str:
    """"directory" or "chain" when the home page lists other businesses, or is one place of a large chain; else ""."""
    says = " \n ".join(text for text, _ in _says(pages))
    body = pages[0].text[:5000] if pages else ""
    if _LISTING.search(says) or re.search(r"\bclaim your (?:free )?listing\b", body, re.I):
        return "directory"
    return "chain" if _CHAIN.search(says) else ""


_SAYS_OF_ITSELF = re.compile(r"\b(?:we are|we're|we\u2019re|is|are|as) (?:an? |the |your |proud to be an? )?([^.!?\n]{3,90})", re.I)


def _places_on(pages: list[Any]) -> frozenset[str]:
    text = pages[0].text[:8000] if pages else ""
    return frozenset(w for m in re.finditer(r"\b([A-Z][a-z]+(?: [A-Z][a-z]+){0,2}),? [A-Z]{2}\b", text) for w in m.group(1).lower().split())


def _found(key: str, text: str, name: str = "", places: frozenset[str] = frozenset()) -> tuple[bool, bool]:
    """(the text calls the business this type, the text calls it a seller to this type)."""
    own = sells = False
    for m in _PATTERNS[key].finditer(text or ""):
        before, after = text[max(0, m.start() - NEAR):m.start()], text[m.end():m.end() + NEAR]
        if _something_else(key, name or text, before, after):
            continue
        if _DONE_TO.search(before):   # "We clean law offices"
            continue
        if not _ends_there(key, after, places) and not _SELLER_AFTER.search(after) and not _NAMED_FIRST.match(text):
            continue
        if key in _BUYS_SUPPLIES and (_SELLER_AFTER.search(after) or _SELLER_BEFORE.search(before)):
            sells = True
        elif not _SERVES.search(before):
            own = True
    if sells and not own and _WORK.search(text) and not _FIXES_THINGS.search(text):   # "Pool Supply & Service": it does the work too
        return True, False
    return own, sells and not own


def _is_seller(key: str, name: str, title: str) -> bool:
    if key not in _BUYS_SUPPLIES:
        return False
    return (bool(_SELLER_NAME.search(name)) and not _WORK.search(name)) or _found(key, name)[1] or _found(key, title)[1]


def _says(pages: list[Any]) -> list[tuple[str, str]]:
    if not pages:
        return []
    home = pages[0]
    heads = list(dict.fromkeys(b.heading for b in home.blocks if b.heading))[:HEADINGS]
    return [(text, home.url) for text in (home.title, *heads) if text]


def confirm(name: str, pages: list[Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """{ok, label, text, url}: whether the business calls itself one of these buyer types, and the words that say so.
    {} when none of the types is one Solwise can recognise. ``seller``: its name or title says it sells to that type; only
    words about doing the work ("roof repair") confirm it then."""
    known = [k for k in keys if k in _PATTERNS]
    if not known:
        return {}
    title = (pages[0].title if pages else "") or ""
    other = not_one_business(pages)
    if other:
        return {"ok": False, "other": other, "label": categories()[known[0]].label}
    if _A_GROUP.search(name) and not _GROUPS & set(known):
        return {"ok": False, "label": categories()[known[0]].label}
    sellers = {key for key in known if _is_seller(key, name, title)}
    places = _places_on(pages)
    for text, url in [*_says(pages), (name, "")]:   # their page first: it can be linked to; a name is the map's record
        for key in known:
            if key == "veterinary_clinics" and re.search(r"\bvets? cent(?:er|re)\b", text, re.I) and not re.search(r"\b(?:pets?|animals?|dogs?|cats?|veterinar\w*)\b", pages[0].text if pages else "", re.I):
                continue   # a Vet Center may be for veterans
            if _found(key, text, name, places)[0] and (key not in sellers or _WORK.search(text)):
                return {"ok": True, "label": categories()[key].label, "text": " ".join(text.split())[:TEXT_LIMIT], "url": url}
    for block in pages[0].blocks[:12] if pages else ():   # "We are a family restaurant": said in a sentence, not in a heading
        for m in _SAYS_OF_ITSELF.finditer(block.text):
            for key in known:
                if key not in sellers and _found(key, m[1], name, places)[0] or key == "property_managers" and re.search(r"\bwe manage\b[^.!?]{0,60}\b(?:buildings?|propert(?:y|ies)|apartments?|homes|plazas?|offices)\b", block.text, re.I):
                    return {"ok": True, "label": categories()[key].label, "text": " ".join(m[0].split())[:TEXT_LIMIT], "url": pages[0].url}
    if sellers:
        return {"ok": False, "seller": True, "label": categories()[next(k for k in known if k in sellers)].label}
    return {"ok": False, "label": categories()[known[0]].label}


def check(cand: Any, pages: list[Any], inputs: Any) -> dict[str, Any]:
    """``confirm`` for a found business. A listing says which of the chosen types it was found as. An older preset kind
    ("trades") has no such record, so its types are worked out from its map tags and only a yes is kept."""
    keys = tuple(k for k in cand.categories if k in categories())
    if keys:
        return confirm(cand.name, pages, keys)
    tags = set(tuple(x) for x in inputs.kind.osm_filters)
    kinds = tuple(c.key for c in categories().values() if tags & set(c.osm))
    # 2026-12-23 (second independent test): a "no" is kept here too. It was dropped, so the main form went on emailing dental labs and
    # directories. A "no" only holds the lead until its owner has looked.
    return confirm(cand.name, pages, kinds) if kinds else {}
