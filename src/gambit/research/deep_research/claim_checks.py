"""Conservative lexical checks that a statement does not claim more than its quotes say.

An exact quote proves only that the source contains those words. These rules look for additional or
changed meaning in the statement. They are deliberately conservative string rules, NOT semantic
entailment verification: they cannot tell whether a paraphrase is faithful, they can pass a statement
whose words all appear in the right order but whose meaning differs, and they will flag some faithful
paraphrases (different words for the same idea). Their job is to stop obvious over-reaches from being
labelled verified, and to say why.

Hard problems (level "unsupported"): the statement contains, and no quote contains,
  * a scope, absolute, frequency or degree term (all, only, unlimited, free, flat, usually, extremely);
  * a recurrence or period word (weekly, per, throughout), a duration unit (day, week, month, year),
    a month, season, weekday, time of day or other temporal word (currently, winter, mornings);
  * a number (digits or number words);
or negation differs (either direction), or the statement uses one side of an antonym pair (open/closed,
free/paid, ...) where the quote uses the other, or a quote carries a narrowing qualifier (new, first,
introductory, limited, ...) that the statement drops, or the roles look reversed (word order differs
from the quote with the same voice, or the voice differs without the expected reordering), or the
statement attributes itself to the company or to an outside party and the cited source is the other kind.
Soft problems (level "partial"): ordinary content words that no quote contains, or a statement whose
terms are covered only by joining separate quotes. Otherwise the level is "full".
Company-name words, hedges (may, likely) and attribution verbs (says, offers, promotes) are ignored.
"""

from __future__ import annotations

import re
from typing import Any

SCOPE = frozenset("""all every everyone everybody always never only any anyone anything entire unlimited free guaranteed
best leading largest lowest cheapest fully completely each none nobody exclusive flat ongoing lifetime nationwide
worldwide most majority""".split())
FREQUENCY_DEGREE = frozenset("""highly very extremely significantly mostly mainly primarily usually often sometimes rarely
typically generally commonly widely extensively exclusively especially particularly""".split())
RECURRENCE = frozenset("""daily weekly monthly yearly annual annually hourly nightly quarterly recurring throughout per""".split())
DURATION_UNITS = frozenset("day week month year hour minute night season semester".split())
MONTHS = frozenset("""january february march april may june july august september october november december""".split())
TEMPORAL = frozenset("""currently now today recently previously formerly soon upcoming past future since until before after
during summer winter spring fall autumn monday tuesday wednesday thursday friday saturday sunday weekend weekday morning
afternoon evening overnight midnight""".split())
NEGATION = frozenset("not no never none nobody nothing without cannot nor neither".split())
NARROWING = frozenset("""introductory intro trial new first limited special promo promotional discount discounted
select selected certain some""".split())
ANTONYMS = [tuple(p.split("/")) for p in """open/closed free/paid before/after increase/decrease more/less more/fewer
higher/lower include/exclude available/unavailable required/optional early/late start/end begin/end grow/shrink
cheap/expensive indoor/outdoor public/private accept/reject allow/prohibit allow/forbid full/empty same/different
win/lose""".split()]
HEDGES = frozenset("""may might could can would should will likely possibly probably perhaps appears appear seems seem
suggests suggest potentially somewhat""".split())
GENERIC = frozenset("""studio company business website site page pages they their them this that these those with from
have been being were was are also more than then when what which while about into over your you our it its has had
does did and the for but who whom how why where there here get use got let see way via off too yet try can""".split())
ATTRIBUTION = frozenset("""says said say states stated state describes described describe mentions mentioned mention
promotes promoted promote advertises advertised advertise highlights highlighted notes reports claims offers offer
offered provides provide provided publicly discusses discussed discuss features shows show lists listed""".split())
IRREGULAR = {"taught": "teach", "sold": "sell", "bought": "buy", "built": "build", "held": "hold", "made": "make",
             "began": "begin", "begun": "begin", "ran": "run", "led": "lead", "paid": "pay", "kept": "keep", "left": "leave",
             "met": "meet", "won": "win", "grew": "grow", "grown": "grow", "gave": "give", "given": "give", "took": "take",
             "taken": "take", "brought": "bring", "chose": "choose", "chosen": "choose", "lost": "lose", "found": "find"}
PARTICIPLES = frozenset(IRREGULAR) | frozenset("shown known seen done run".split())
AUXILIARIES = frozenset("is are was were be been being am".split())
FUNCTION_WORDS = frozenset("""the and for with from that this are was were has have had been being its their into over than
then also who how why where there here get use by of in on at to a an as or is be it we our you your""".split())
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split())}
NUMBER_WORDS.update({"thirty": "30", "forty": "40", "fifty": "50", "hundred": "100", "thousand": "1000", "million": "1000000"})
COMPANY_VOICE = re.compile(
    r"\b(?:the (?:studio|company|business|owners?|team|gym)|its (?:website|site)|the (?:website|site))\s+"
    r"(?:(?:publicly|also|clearly)\s+)?(?:says?|said|states?|stated|advertis\w+|promot\w+|claims?|claimed|describes?|"
    r"described|lists?|listed|announces?|announced|markets?|touts?)\b|\baccording to (?:the )?(?:studio|company|business|its website|the website)\b")
OUTSIDE_VOICE = re.compile(
    r"\b(?:reviewers?|customers?|clients?|members?|patrons?|users?|critics?|journalists?|reporters?|analysts?)\s+"
    r"(?:(?:also|often|have|had)\s+)?(?:say|said|says|reported?|reports?|wrote|write|described?|noted?|complained?|praised?|"
    r"mentioned?|claimed?|stated?)\b|\b(?:news|press|media)\s+(?:reports?|said|says|coverage)\b|"
    r"\baccording to (?!the (?:studio|company|business|owners?|team|website|site)|its )\w+")
_WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
MAX_LISTED = 8


def stem(word: str) -> str:
    """A small, consistent suffix stripper so classes/class, booking/book, times/time and taught/teach match."""
    w = IRREGULAR.get(word.lower(), word.lower())
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith(("sses", "ches", "shes", "xes", "zzes")):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        w = w[:-1]
    if w.endswith("ing") and len(w) > 5:
        w = w[:-3]
    elif w.endswith("ed") and len(w) > 4:
        w = w[:-2]
    if w.endswith("e") and len(w) > 4:
        w = w[:-1]
    return w


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def _numbers(text: str, tokens: list[str]) -> dict[str, str]:
    """Normalised value -> the form written in the text ("2" for "two"), so reasons can quote the original."""
    found = {n.replace(",", "").rstrip("."): n for n in _NUMBER.findall(text)}
    found.update({NUMBER_WORDS[t]: t for t in tokens if t in NUMBER_WORDS})
    return found


def _negations(tokens: list[str]) -> set[str]:
    return {t for t in tokens if t in NEGATION or t.endswith("n't")}


_TEMPORAL_STEMS = frozenset(stem(w) for w in TEMPORAL)
# Verbs that relate two parties, so swapping the parties changes the meaning. Past tense (-ed) and irregular
# forms are recognised without this list; it exists for present tense ("sells", "trains").
RELATION_VERBS = frozenset(stem(w) for w in """acquire buy sell own hire fire beat defeat replace merge sue purchase supply
employ train teach serve pay owe invest fund found lead manage run operate contract join leave""".split())
_ORDER_IGNORED = frozenset(stem(w) for w in FUNCTION_WORDS | HEDGES | set(ATTRIBUTION) | NEGATION | AUXILIARIES)
_HANDLED = SCOPE | FREQUENCY_DEGREE | RECURRENCE | MONTHS | NEGATION | NARROWING | set(NUMBER_WORDS) | TEMPORAL


def _passive_participles(tokens: list[str]) -> set[str]:
    """Stems of the verbs used in a passive construction (be + participle): "are taught" -> {"teach"}."""
    found = set()
    for i, token in enumerate(tokens):
        if token in AUXILIARIES:
            nxt = tokens[i + 1 : i + 3]
            if nxt and (nxt[0].endswith("ed") or nxt[0] in PARTICIPLES):
                found.add(stem(nxt[0]))
            elif len(nxt) == 2 and nxt[0].endswith("ly") and (nxt[1].endswith("ed") or nxt[1] in PARTICIPLES):
                found.add(stem(nxt[1]))
    return found


def _core(statement: str, quotes: list[str], company_name: str) -> dict[str, Any]:
    s_tokens, q_text = _tokens(statement), " ".join(quotes)
    q_tokens = _tokens(q_text)
    q_set, q_stems = set(q_tokens), {stem(t) for t in q_tokens}
    s_set, s_stems = set(s_tokens), {stem(t) for t in s_tokens}
    name_stems = {stem(t) for t in _tokens(company_name)}
    out: dict[str, Any] = {"scope_terms": [], "unmatched_terms": [], "numbers": [], "dropped_qualifiers": [],
                           "negation": [], "contradictions": [], "reasons": []}

    scope = sorted({t for t in s_tokens if (t in SCOPE or t in FREQUENCY_DEGREE or t in RECURRENCE or t in MONTHS)
                    and t not in q_set})
    scope += sorted({t for t in s_tokens if stem(t) in _TEMPORAL_STEMS and stem(t) not in q_stems and t not in scope})
    # a duration unit is compared by stem, so "weeks" matches "week"; "weekly" is a recurrence word above
    scope += sorted({t for t in s_tokens if stem(t) in DURATION_UNITS and t not in RECURRENCE and stem(t) not in q_stems})
    if "may" in scope and not re.search(r"\bmay\s+(?:\d|in\b)|\bin\s+may\b", statement.lower()):
        scope.remove("may")  # "may" is a month only when written like one; otherwise it is a hedge
    if scope:
        out["scope_terms"] = scope
        out["reasons"].append("the statement uses scope, period, time or frequency wording that the quotes do not contain: "
                              + ", ".join(f'"{t}"' for t in scope))

    s_numbers = _numbers(statement, s_tokens)
    q_numbers = _numbers(q_text, q_tokens)
    missing = sorted(s_numbers[v] for v in set(s_numbers) - set(q_numbers))
    if missing:
        out["numbers"] = missing
        out["reasons"].append("number(s) in the statement are not in the quotes: " + ", ".join(missing))

    s_neg, q_neg = _negations(s_tokens), _negations(q_tokens)
    if s_neg != q_neg:
        out["negation"] = sorted(s_neg ^ q_neg)
        out["reasons"].append("negation differs between the statement and the quotes: "
                              + ", ".join(f'"{t}"' for t in out["negation"]))

    for a, b in ANTONYMS:
        sa, sb = stem(a), stem(b)
        for x, y, wx, wy in ((sa, sb, a, b), (sb, sa, b, a)):
            if x in s_stems and x not in q_stems and y in q_stems:
                out["contradictions"].append(f"{wx} / {wy}")
                out["reasons"].append(f'possible contradiction: the statement says "{wx}" where the quote says "{wy}"')

    dropped = sorted({t for t in q_tokens if t in NARROWING and t not in s_set})
    if dropped:
        out["dropped_qualifiers"] = dropped
        out["reasons"].append("the quotes carry qualifier(s) the statement leaves out: "
                              + ", ".join(f'"{t}"' for t in dropped))

    unmatched = []
    for token in dict.fromkeys(s_tokens):
        if (len(token) < 3 or token in HEDGES or token in GENERIC or token in ATTRIBUTION or token in _HANDLED
                or stem(token) in DURATION_UNITS or stem(token) in _TEMPORAL_STEMS):
            continue
        if stem(token) in name_stems or stem(token) in q_stems:
            continue
        unmatched.append(token)
    if unmatched:
        out["unmatched_terms"] = unmatched[:MAX_LISTED]
        out["reasons"].append("terms in the statement that are not in the quotes: "
                              + ", ".join(f'"{t}"' for t in unmatched[:MAX_LISTED]))
    out["hard"] = bool(scope or missing or out["negation"] or out["contradictions"] or dropped)
    out["level"] = "unsupported" if out["hard"] else ("partial" if unmatched else "full")
    return out


def _order_problem(statement: str, quote: str) -> str | None:
    """Whether the parties of a relation look reversed.

    Only meaningful around a relation verb that statement and quote share (a past-tense or irregular verb,
    or one of ``RELATION_VERBS``). Entities that the quote puts before the verb are "left", after it "right".
    Same voice: a left entity appearing after a right one in the statement is a swap. Voice change: a swap is
    expected, so none is suspicious, but only when the passive side names an agent ("by"). Reordering within a
    side (for example "Pilates and Lagree" vs "Lagree & Pilates") and sentences with no shared relation verb
    are not compared at all."""
    s_tokens, q_tokens = _tokens(statement), _tokens(quote)
    q_first: dict[str, int] = {}
    for i, token in enumerate(q_tokens):
        if len(token) >= 3 and stem(token) not in _ORDER_IGNORED:
            q_first.setdefault(stem(token), i)
    s_first: dict[str, int] = {}
    for i, token in enumerate(s_tokens):
        if stem(token) in q_first:
            s_first.setdefault(stem(token), i)
    verbs = {stem(t) for t in s_tokens + q_tokens
             if stem(t) in s_first and ((t.endswith("ed") and len(t) > 4) or t in PARTICIPLES or t in IRREGULAR
                                        or stem(t) in RELATION_VERBS)}
    entities = set(s_first) - verbs
    s_passive, q_passive = _passive_participles(s_tokens), _passive_participles(q_tokens)
    for verb in verbs:
        left = [e for e in entities if q_first[e] < q_first[verb]]
        right = [e for e in entities if q_first[e] > q_first[verb]]
        if not left or not right:
            continue
        swapped = any(s_first[r] < s_first[l] for r in right for l in left)
        statement_passive, quote_passive = verb in s_passive, verb in q_passive
        if statement_passive == quote_passive:
            if swapped:
                return "word order differs from the quote (subject and object may be reversed)"
        elif not swapped and ("by" in s_tokens if statement_passive else "by" in q_tokens):
            return ("the voice changes (active/passive) but the order of the parties does not, so subject and object "
                    "may be reversed (word order)")
    return None


def check_support(statement: str, quotes: list[str], company_name: str = "",
                  origins: list[str] | None = None) -> dict[str, Any]:
    """Compare a statement with the quotes cited for it. Pure function; makes no model call.

    ``origins`` is the kind of source each quote came from ("company_website" or anything else)."""
    result = _core(statement, quotes, company_name)
    reasons = result["reasons"]
    extra_hard = False

    best = max(quotes, key=lambda q: len(set(_tokens(q)) & set(_tokens(statement)))) if quotes else ""
    problem = _order_problem(statement, best) if best else None
    result["order"] = problem
    if problem:
        reasons.append(problem)
        extra_hard = True

    combined = False
    if len(quotes) > 1 and result["level"] == "full" and not extra_hard:
        singles = [_core(statement, [q], company_name) for q in quotes]
        if not any(s["level"] == "full" for s in singles):
            combined = True
            reasons.append("the statement combines terms from separate quotes; no single quote supports all of it")
    result["combined_quotes"] = combined

    result["attribution"] = None
    if origins:
        lowered = statement.lower()
        own_only = all(o == "company_website" for o in origins)
        if COMPANY_VOICE.search(lowered) and "company_website" not in origins:
            result["attribution"] = "attributed to the company, but the cited source is an outside page"
        elif OUTSIDE_VOICE.search(lowered) and own_only:
            result["attribution"] = "attributed to an outside party, but the cited page is the company's own website"
        if result["attribution"]:
            reasons.append(result["attribution"])
            extra_hard = True

    if result["hard"] or extra_hard:
        result["level"] = "unsupported"
    elif result["unmatched_terms"] or combined:
        result["level"] = "partial"
    else:
        result["level"] = "full"
    return result
