"""How good are Discover's results? (2026-12-23) Runs real questions on a catalogue file and scores them against saved judgments.

    python scripts/benchmark_discover.py catalogue.db            # scores, evidence, freshness and speed
    python scripts/benchmark_discover.py catalogue.db --show 8   # also the first 8 results of each question, to judge

Judgments live in docs/research-science/benchmark.json: 2 answers the question, 1 is partly right, 0 is wrong. One set of questions was
judged by the model that built the search; two others were written and judged by separate reviewers, and only those say anything about
questions the search was not built for. Both are a regression guard, not
validation by working scientists. P@5 divides by five places even when fewer came back, so a search that finds one right answer scores
0.2 there and 1.0 under "right of those shown". A result nobody judged is counted apart and never as right."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gambit.opportunities import match, place, profile, search  # noqa: E402
from gambit.opportunities.catalog import Catalog, status_on  # noqa: E402

FILE = ROOT / "docs" / "research-science" / "benchmark.json"


def ask_for(cat: Catalog, text: str, today: str, sort: str = "relevance") -> search.Ask:
    """Exactly what the page does with a typed sentence, through its address."""
    there = place.from_query(place.to_query(place.typed(cat, place.from_pairs([("q", text), ("sort", sort)]), today)))
    return there.ask


def plain(cat: Catalog, text: str, today: str) -> list[str]:
    """The baseline: an ordinary text search for the same words, open ones only."""
    status = search.index(cat).status(today)
    found = search._text_scores(cat, text)
    return [i for i in sorted(found, key=lambda i: (-found[i], i)) if status.get(i) not in (None, "closed")][:10]


def gain(grades: list[int]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(grades))


def evidence(cat: Catalog) -> tuple[int, int, int]:
    """(facts with a quote that is not word for word in the record's own text, facts checked, facts an employer set in a form field)."""
    wrong = checked = form = 0
    for o in cat.all():
        text = " ".join(f"{o['title']} {o['body']} {o['place']}".split())
        quotes = [t["quote"] for t in o["tags"] if t["facet"] in ("discipline", "skill", "studies", "career")]
        quotes += [o["facts"][k]["quote"] for k in ("degree", "years") if o["facts"].get(k)]
        if o["source"] != "grants_gov":
            quotes += [q for q in (o["facts"].get("pay_quote"), *(o["facts"].get("pay_lines") or ()), o["facts"].get("work_quote"), *(x["quote"] for x in o["facts"]["limits"]), *(o["facts"].get("year_lines") or ()), (o["facts"].get("shut_out") or {}).get("quote")) if q]
        for q in quotes:
            if "set by the employer" in q.lower():   # there is no sentence to quote, and the page says where it comes from
                form += 1
                continue
            checked += 1
            wrong += " ".join(q.removesuffix(" \u2026").split()) not in text
    return wrong, checked, form


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("catalogue")
    parser.add_argument("--show", type=int, default=0)
    parser.add_argument("--only", default="")
    parser.add_argument("--today", default=date.today().isoformat())
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cat, data = Catalog.reader(args.catalogue), json.loads(FILE.read_text(encoding="utf-8"))
    people = {k: profile.from_resume(v["resume"], today=args.today).edited(goals=v.get("goals", ())) for k, v in data["people"].items()}
    sets = [("builder", [{**q, "judged": data["judgments"].get(q["id"], {})} for q in data["questions"]]), ("reviewer", [{"id": f"r{n}", **q} for n, q in enumerate(data["auditor"]["questions"], 1)]),
            ("second reviewer", [{"id": f"s{n}", **q} for n, q in enumerate(data["reviewer2"]["questions"], 1)])]
    summary = []
    for name, questions in sets:
        scores: dict[str, list[float]] = {k: [] for k in ("p5", "p10", "shown", "ndcg", "base5", "same5")}
        unjudged = empty = plain_unjudged = 0
        for q in questions:
            if args.only and args.only not in q["id"]:
                continue
            me, judged = people.get(q.get("person", "")), q["judged"]
            ask = ask_for(cat, q["text"], args.today, q.get("sort", "relevance"))
            found = search.run(cat, ask, args.today, me)
            strict = len(found.rows[:10])
            shown = (found.rows + found.close)[:10]   # as the page lists them: what has all of it, then near ones with what each misses
            grades = [judged.get(o["id"]) for o in shown]
            unjudged += grades.count(None)
            empty += not strict
            marks = [g or 0 for g in grades]
            best = sorted(judged.values(), reverse=True)[:10]   # every judged answer, in the best possible order
            scores["p5"].append(sum(m >= 1 for m in marks[:5]) / 5)
            scores["p10"].append(sum(m >= 1 for m in marks) / 10)
            scores["shown"] += [sum(m >= 1 for m in marks[:strict]) / strict] if strict else []
            scores["ndcg"].append(min(1.0, gain(marks) / gain(best)) if best and gain(best) else 0.0)
            if q["text"]:   # a question with no words, only a person, has nothing a text search could look for
                base = [judged.get(i) for i in plain(cat, q["text"], args.today)[:5]]
                plain_unjudged += base.count(None)
                scores["base5"].append(sum((g or 0) >= 1 for g in base) / 5)
                scores["same5"].append(scores["p5"][-1])
            print(f"{q['id']:14} {found.total:5} match, {len(found.close):2} close  P@5 {scores['p5'][-1]:.1f}  right {sum(m >= 1 for m in marks):2} of {len(marks):2} shown  unjudged {grades.count(None):2}  | {q['text'][:76]}")
            if args.show:
                parts = [*ask.about, *(f"{k}={'/'.join(v)}" for k, v in ask.filters.items()), *([f"words={ask.words}{' (any)' if ask.any_word else ''}"] if ask.words else []), *(["any subject"] if ask.any_topic else []),
                         *([ask.place] if ask.place else []), *(["paid"] if ask.paid else [])]
                print("     read as:", ", ".join(parts))
                for o, g in list(zip(shown, grades))[:args.show]:
                    fit = match.compare(o, me).label if me else ""
                    print(f"     {'?' if g is None else g} {o['id']} {o['title'][:70]} | {o['org'][:18]} | {o['type'][:9]} | {o['place'][:24]} | {fit}")
        mean = lambda k: statistics.mean(scores[k]) if scores[k] else 0.0  # noqa: E731
        if scores["p5"]:
            summary.append(f"{name}'s {len(scores['p5'])} questions: P@5 over five places {mean('p5'):.3f}, P@10 over ten {mean('p10'):.3f}, right of those called a match {mean('shown'):.3f}, nDCG@10 {mean('ndcg'):.3f}; "
                           f"no full match for {empty}; {unjudged} results nobody judged. On the {len(scores['base5'])} with words: page {mean('same5'):.3f}, plain text search {mean('base5'):.3f} ({plain_unjudged} of its {5 * len(scores['base5'])} results nobody judged)")
    for sort, label in (("fit", "Fits me now"), ("goals", "Toward my goals")):
        got = [(k, o, data["matching"]["judged"][k][sort].get(o["id"])) for k, v in data["matching"]["people"].items()
               for o in search.run(cat, search.Ask(sort=sort), args.today, profile.from_resume(v["resume"], today=args.today).edited(goals=v["goals"])).rows[:10]] if not args.only else []
        if got:
            marks = [g for _, _, g in got]
            summary.append(f"{label}, first ten for six people: {marks.count(2)} sound, {marks.count(1)} worth a look, {marks.count(0)} wrong, {marks.count(None)} nobody judged")
        if sort == "goals" and got:   # what the page puts under "Good next steps"; the rest is under "Further off"
            marks = [g for _, o, g in got if o["step"]]
            summary.append(f"  of these under \"Good next steps\": {marks.count(2)} sound, {marks.count(1)} worth a look, {marks.count(0)} wrong, {marks.count(None)} nobody judged")
        if args.show:
            for k, o, g in got:
                print(f"   {label[:6]} {k:15} {'?' if g is None else g} {o['id']} {o['title'][:70]} | {o['org'][:16]} | {o['type'][:9]} | {match.line(o['fit'])[1][:90]}")
    wrong, checked, form = evidence(cat)
    rows = cat.all()
    stale = sum(status_on(o, args.today) == "unconfirmed" for o in rows)
    timings = []
    for q in data["questions"] * 3:
        start = time.perf_counter()
        search.run(cat, ask_for(cat, q["text"], args.today), args.today, people.get(q.get("person", "")))
        timings.append(1000 * (time.perf_counter() - start))
    timings.sort()
    print("\n" + "\n".join(summary))
    print(f"evidence: {checked} quoted facts, {wrong} not word for word in their posting; {form} facts from a form field the employer filled in")
    print(f"freshness: {len(rows)} records, {stale} not confirmed in the last week, {sum(status_on(o, args.today) == 'closed' for o in rows)} closed (never shown as results)")
    print(f"search time: median {timings[len(timings) // 2]:.0f} ms, 95th percentile {timings[int(len(timings) * .95)]:.0f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
