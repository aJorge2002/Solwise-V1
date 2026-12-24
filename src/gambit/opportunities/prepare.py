"""Getting ready to apply (2026-12-23): a checklist from the posting's own requirements, and a short note the person can copy.

Nothing is sent and nothing is invented. Every claim about the person is a whole line of their own résumé, word for word; every claim
about the opportunity is from its posting. The official page comes first: a note never replaces the way a posting says to apply."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from gambit.opportunities import match
from gambit.opportunities.profile import ADDED, Profile
from gambit.opportunities.taxonomy import BY_KEY, in_sentence

MAX_LINES = 4
_STUDENT_WORDS = lambda facts: f"a current {match._students(facts['studying']['levels'])} student" if facts.get("studying") else "studying now"  # noqa: E731
_RULES = {"nationality": "Check that your nationality is one it accepts.", "citizen": "Check the citizenship rule.", "clearance": "Check the security clearance rule.", "sponsorship": "Check that you can work there without a visa from the employer.",
          "sponsors": "If you need a visa, ask about it early.", "permission": "Have your permission to work there ready to show."}
_LIST_LINE = re.compile(r"^(technical |core |key )?(skills?|tools|languages|coursework|software)\b", re.I)


def checklist(o: Mapping[str, Any], me: Profile) -> list[dict[str, str]]:
    """What to have ready, in order, each with the posting's words when there are some."""
    facts, funding = o["facts"], o["source"] == "grants_gov"
    out = [{"words": "Read the whole notice first. It has the full rules and forms." if funding else "Read the whole posting first, and apply the way it says to.", "quote": ""}]
    award = facts.get("award") or {}
    if funding and award:
        first = {"person": "You send this yourself. Start an account on the sponsor's own site early.", "sponsor": "Find a sponsor and talk to its research office early. It sends the application with you.",
                 "university": "This one is for universities. Ask yours whether it has, or plans, such a program.", "company": "This one is for small companies. A person cannot apply without one."}[award["submits"]]
        out.append({"words": first, "quote": ""})
        if award.get("citizen"):
            out.append({"words": award["citizen"], "quote": ""})
    elif funding and facts.get("through_institution"):
        words = "Find a sponsor and talk to its research office early. It submits the application with you." if o["type"] == "fellowship" else "Talk to your organization's research office early. It has to submit the application."
        out.append({"words": words, "quote": ""})
    elif funding and _person(o):
        out.append({"words": "A person can apply. Check the other rules in the notice, such as age, citizenship or one entry each.", "quote": ""})
    elif funding:
        out.append({"words": "The listing does not settle whether a person can apply. Find who may submit in the full notice first.", "quote": ""})
    step = facts.get("first_step")
    if step:
        out.append({"words": "It has an earlier step with its own date." + (" You cannot apply without it." if step["must"] else ""), "quote": step["quote"]})
    if funding and facts.get("many_dates") == "next":
        out.append({"words": "Check the due dates on the program's own page. This is the next one we know of.", "quote": facts.get("dates_said") or ""})
    elif funding and facts.get("many_dates"):
        out.append({"words": "Look up the due dates in the notice. The day it ends is only the last one.", "quote": ""})
    degree = facts.get("degree")
    if degree:
        words = f"Show that you are {_STUDENT_WORDS(facts)}, with your expected date." if degree["least"] == "none" else f"Show your {match.degree_word(degree)}" + ("." if degree["firm"] else ", or the experience you would offer instead.")
        out.append({"words": words, "quote": degree["quote"]})
    asked = [t for t in o["tags"] if t["facet"] == "skill" and t["strength"] in ("title", "required") and t["value"] in BY_KEY]
    if asked:
        show = [BY_KEY[t["value"]].label for t in asked if t["value"] in me.skills]
        rest = [BY_KEY[t["value"]].label for t in asked if t["value"] not in me.skills]
        if show:
            out.append({"words": f"Point to where you used {_and(show)}.", "quote": ""})
        if rest and not me.empty:
            out.append({"words": f"Decide what to say about {_and(rest)}. The posting asks for {'it' if len(rest) == 1 else 'them'}, and your résumé does not show {'it' if len(rest) == 1 else 'them'}.", "quote": ""})
    if facts.get("years"):
        n, with_degree, _ = match.years_for(o, me)
        if n:
            out.append({"words": f"Count your experience against the {n} year{'' if n == 1 else 's'} it asks for{with_degree}. It has to be of the kind the posting means.", "quote": facts["years"]["quote"]})
    out += [{"words": _RULES[x["kind"]], "quote": x["quote"]} for x in facts.get("limits") or []]
    if o.get("source_status") == "forecast":
        out.append({"words": "It is not open yet, and its planned days can change. Look at the notice again before you plan around them.", "quote": ""})
    elif not o["deadline"] and facts.get("deadline_quote"):
        out.append({"words": "Check the closing date on the posting. We could not read it for sure.", "quote": facts["deadline_quote"]})
    elif not o["deadline"]:
        out.append({"words": "We found no closing date, so it may close without notice.", "quote": ""})
    return out


def _person(o: Mapping[str, Any]) -> bool:
    return any(t["facet"] == "applicant" and t["value"] == "individual" for t in o["tags"])


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _own_lines(o: Mapping[str, Any], me: Profile) -> list[str]:
    """The person's own résumé lines that name what this posting names, the ones that name most first. A bare list of skills is
    left out when a line says what they did with them."""
    named = {t["value"] for t in o["tags"] if t["facet"] in ("skill", "discipline")}
    lines: dict[str, int] = {}
    for key, line in {**me.skills, **me.fields}.items():
        if key in named and line != ADDED and len(line) <= 240:
            lines[line] = lines.get(line, 0) + 1
    did = [x for x in lines if not _LIST_LINE.match(x)] or list(lines)
    best = sorted(did, key=lambda x: -lines[x])[:MAX_LINES]
    if me.level_quote and me.level_quote not in (*best, ADDED):
        best = best[:MAX_LINES - 1] + [me.level_quote]
    return best


def note(o: Mapping[str, Any], me: Profile, *, name: str) -> str:
    """A plain note to copy, or "" when there is nothing of the person's to put in it."""
    if me.empty:
        return ""
    lines, facts = _own_lines(o, me), o["facts"]
    mine = [in_sentence(t["value"]) for t in o["tags"] if t["facet"] == "skill" and t["value"] in me.skills and t["value"] in BY_KEY]
    said = "\n".join(f"- {line}" for line in lines)
    end = f"Thank you,\n{name}".rstrip()
    if o["source"] == "grants_gov":
        number = f" ({facts['number']})" if facts.get("number") else ""
        parts = ["Hello,", f"I would like to ask about \u201c{o['title']}\u201d{number} from the {o['org']}. The notice is at {o['url']}.",
                 f"What I would bring, from my résumé:\n{said}" if said else "",
                 "Could you tell me whether our research office can submit an application for this, and what you would need from me and by when?" if facts.get("through_institution")
                 else "I plan to apply on my own. Is there anything I should send or do before the closing date besides the application itself?" if _person(o) else "Could you tell me who may submit an application, and what you would need from me and by when?", end]
    else:
        parts = [f"Hello {o['org']} team,", f"I am applying for the {o['title']} role." + (f" You ask for {_and(mine[:5])}." if mine else ""), f"From my résumé:\n{said}" if said else "",
                 "I would be glad to tell you more.", end]
    return "\n\n".join(p for p in parts if p)
