"""Discover (2026-12-23): Research & Science opportunities a person can apply for, with their résumé if they choose.

Private and owner scoped. A page reads the catalogue file and never calls out; the catalogue is built by a command
(``python -m gambit.opportunities.sync``). The résumé is the one from the résumé page and never leaves this server. Every
change a person makes is a POST with the form's token from the same origin, and returns to the search it was made on. Reading a
kept search also marks it as looked at, and only when the visit comes from this site."""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from functools import wraps
from typing import Any
from urllib.parse import urlencode

from flask import abort, g, make_response, redirect, render_template, request, session, url_for

from gambit.opportunities import degrees, follow, match, place as places, profile, query, search, sources
from gambit.opportunities.catalog import Catalog, CatalogMissing, local_day, status_on
from gambit.opportunities.own import MAX_SAVED, MAX_SEARCHES, MAX_SUBJECT, STAGES, DiscoverStore, Prefs
from gambit.opportunities.taxonomy import BY_KEY, DEGREES, DISCIPLINES
from gambit.web import discover_business as biz, discover_view as view

ENDPOINTS = ("work_discover", "work_discover_save", "work_discover_matching", "work_discover_you", "work_discover_you_save", "work_discover_resume", "work_discover_searches", "work_discover_progress")
# Shown in the search box: the first one that finds something in this catalogue, so the example never fails (UX audit 1, finding 3)
EXAMPLES = ("Paid internships for undergraduates", "Entry level lab jobs in California", "Machine learning jobs in drug discovery", "Genomics jobs with Python", "Neuroscience")
EMPTY_PREFS = Prefs()
_PLAIN_TITLE = frozenset("clinical trial allowed optional required grant grants program programs research award awards parent national institute independent with from that this".split())   # on most notices, so they join nothing
_LEVELS = (("", "Use my résumé"), ("undergraduate", "Undergraduate student"), ("graduate", "Graduate student"), ("no", "Not a student now"))


def register_discover_routes(app: Any, *, auth_on: Callable[[], bool], ensure_csrf: Callable[[], str], check_csrf: Callable[[], None],
                             require_same_origin: Callable[[], None], catalog: Callable[[], Catalog | None], store: Callable[[], DiscoverStore],
                             resume_text: Callable[[str], str], add_resume: Callable[[str, str], bool], business: Callable[[str], dict[str, Any]],
                             today: Callable[[], str] = lambda: local_day()) -> None:
    examples: dict[tuple, str] = {}

    def example(cat: Catalog, now: str) -> str:
        key = (cat.version(), now)
        if key not in examples:
            examples.clear()
            examples[key] = next((e for e in EXAMPLES if search.run(cat, places.typed(cat, places.from_query(urlencode({"q": e})), now).ask, now).total >= 5), "Biology")
        return examples[key]

    def tell(words: str, undo: str = "", undo_op: str = "", *, to: str = "work_discover_matching", **fields: str) -> None:
        """A message, and what its Undo sends: ``to`` is one of our own form endpoints, ``fields`` what that form would carry."""
        fields = fields or ({"op": undo_op or "restore", "key": undo} if undo else {})
        session["discover_notice"] = {"words": words, "undo": bool(fields), "to": to, "fields": {k: v[:1500] for k, v in fields.items()}}

    def framed(template: str, status: int = 200, **values: Any) -> Any:
        get = app.extensions.get("agency_frame")
        ctx = get() if get is not None else None
        shown = {} if ctx is None else {k: v for k, v in ctx.items() if k not in ("actor", "service", "agency_id")}
        response = make_response(render_template(template, layout="" if ctx is None else "agency/_layout.html", page="work", **{**shown, **values}), status)
        response.headers["Cache-Control"] = "no-store"
        return response

    def without_list(owner: str) -> Any:
        """No catalogue here, or one that cannot be read: say so, and still show what this person saved."""
        try:
            kept = store().saved(owner)
        except sqlite3.Error:
            kept = []
        return framed("work_discover.html", ready=False, kept=kept)

    def readable(work: Callable[[], Any]) -> Callable[[], Any]:
        @wraps(work)
        def run() -> Any:
            try:
                return work()
            except sqlite3.DatabaseError:   # damaged after it was opened, or older than this code
                logging.getLogger(__name__).exception("The opportunity catalogue could not be read")
                return without_list(guard())
        return run

    def guard() -> str:
        if not auth_on():
            abort(404)
        return g.user.id

    def post_guard() -> str:
        owner = guard()
        require_same_origin()
        check_csrf()
        return owner

    def back() -> Any:
        """To the search the press was made on, rebuilt from its known parts. Never an address from the form."""
        text = places.to_query(places.from_query(request.form.get("back")))
        return redirect(url_for("work_discover") + (f"?{text}" if text else ""), 303)

    def who(owner: str) -> tuple[Prefs, profile.Profile, bool]:
        """(their choices, the profile they lead to, whether a résumé is saved)."""
        prefs, text = store().prefs(owner), resume_text(owner)
        read = profile.from_resume(text, today=today()) if text else profile.Profile()
        return prefs, read.edited(removed=prefs.removed, added=prefs.added, goals=prefs.goals if goals_on() else (), degree=prefs.degree, student=prefs.student, subject=prefs.subject, study=prefs.study), bool(text)

    def goals_on() -> bool:
        """"Toward my goals" is off: on twelve people it was not built for, 10 of 40 next steps were sound (re-test 6). What a person chose before is kept."""
        return bool(app.config.get("DISCOVER_GOALS"))

    def level_asked(prefs: Prefs, has_resume: bool, owner: str) -> dict[str, Any] | None:
        """What to ask about their level: whether what we read is right, or to choose it when we could not tell. None once they answered."""
        read = profile.from_resume(resume_text(owner), today=today()) if has_resume else profile.Profile()
        if not has_resume:
            return None if prefs.degree or prefs.student else {"words": "", "reading": "", "changed": False}
        if read.reading and prefs.level_read == read.reading or not read.reading and (prefs.degree or prefs.student):
            return None
        return {"words": view.level_words(read) if read.level_sure else "", "reading": read.reading, "changed": bool(prefs.level_read)}

    def from_this_site() -> bool:
        return request.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none")

    def related_to(cat: Catalog, o: dict[str, Any], me: profile.Profile | None, saved: frozenset[str], here: places.Place) -> tuple[list[dict], int]:
        ix, now = search.index(cat), today()
        fields = [t["value"] for t in o["tags"] if t["facet"] == "discipline"]
        skills = [t["value"] for t in o["tags"] if t["facet"] == "skill"]
        near: dict[str, float] = {}
        for facet, keys, weight in (("discipline", fields, 2.0), ("skill", skills, 1.0)):
            for key in keys:
                for oid in ix.having.get((facet, key), ()):
                    near[oid] = near.get(oid, 0.0) + weight * search._STRENGTH.get(ix.strength.get((oid, key), ""), 1.0)
        near.pop(o["id"], None)
        alive = [i for i in near if near[i] >= 4 and status_on(ix.rows[i], now) != "closed" and (ix.rows[i]["source"] == "grants_gov") == (o["source"] == "grants_gov")]
        if not alive and o["source"] == "grants_gov":   # a notice that names no field: others of the same kind and purpose
            words = lambda r: {w for w in re.findall(r"[a-z]{4,}|\b[a-z]\d\d\b", r["title"].lower()) if w not in _PLAIN_TITLE}  # noqa: E731
            own = words(o)
            near = {i: 4.0 + len(own & words(r)) for i, r in ix.rows.items() if i != o["id"] and r["source"] == "grants_gov" and r["type"] == o["type"] and len(own & words(r)) >= 2}
            alive = [i for i in near if status_on(ix.rows[i], now) != "closed"]
        best = cat.many(sorted(alive, key=lambda i: (-near[i], ix.rows[i]["org"] == o["org"], i))[:5])
        for item in best:
            item["status"], item["fit"] = status_on(item, now), match.compare(item, me) if me else None
        shown = lambda x: {**view.row(x, now, saved, ""), "href": view.picked(here, x["id"])}  # noqa: E731 - the search stays as it is
        there = sum(r["org"] == o["org"] and ix.status(now)[i] != "closed" for i, r in ix.rows.items())   # what "See all" opens
        return [shown(b) for b in best], there

    def side(name: str, query: str = "") -> str:
        """Which side a person is on, kept for this session with its last search, so switching there and back loses nothing. Returns
        the other side's last search."""
        kept = session.get("discover") or {}
        new = {**kept, "side": name, name: query[:1500]}
        if new != kept:
            session["discover"] = new
        return new.get("research" if name == "business" else "business", "")

    def in_agency() -> bool:
        get = app.extensions.get("agency_frame")
        return get is not None and get() is not None

    @app.get("/work/discover", endpoint="work_discover")
    @readable
    def work_discover() -> Any:
        owner = guard()
        csrf = ensure_csrf()
        cat = catalog()
        if not request.args and ((session.get("discover") or {}).get("side") or ("business" if in_agency() else "research")) == "business":
            return redirect(url_for("work_discover", **{"for": "business"}), 302)   # back to the side they were on; an agency starts with its leads
        if request.args.get("for") == "business":
            return business_side(owner, cat)
        if cat is None:
            return without_list(owner)
        now, ix = today(), search.index(cat)
        here = places.from_pairs(request.args.items(multi=True))
        if request.args.get("go") or here.q and not set(request.args) - {"q"}:   # a link with only the sentence is a search too
            text = places.to_query(places.typed(cat, here, now))
            if request.args.get("go") or text != places.to_query(here):
                return redirect(url_for("work_discover") + (f"?{text}" if text else ""), 302)
        prefs, profile_, has_resume = who(owner)
        me = profile_ if prefs.matching and not profile_.empty else None
        kept = store().saved(owner)
        by_kept = {x["opportunity_id"]: x for x in kept}
        saved = frozenset(by_kept)
        a = here.ask
        narrowed = bool(a.about or a.words or a.filters or a.place or a.not_state or a.org or a.paid or a.no_phd or a.visa or a.no_degree or a.pay or a.sector or a.takes or a.month or a.doctor or a.within or a.prefer)
        usable = a.sort != "relevance" and (a.sort not in ("fit", "goals") or me is not None and (a.sort == "fit" or me.goals))
        sort = a.sort if usable else "relevance" if narrowed or me is not None else "newest"   # not in the address: only what a person chose is
        found = search.run(cat, search.Ask(n=MAX_SAVED) if here.saved else replace(here.ask, sort=sort), now, me, only=list(by_kept) if here.saved else None)
        if here.saved:   # newest saved first; one the catalogue dropped is still shown from what was kept
            by_id = {o["id"]: o for o in found.rows}
            found.rows = [by_id.get(x["opportunity_id"]) or {"gone": True, **x} for x in kept]
        pick = cat.get(here.pick) if here.pick else None
        chosen = pick or next((cat.get(o["id"]) for o in (*found.rows, *found.close) if not o.get("gone")), None)
        searches = store().searches(owner)
        news = follow.whats_new(cat, searches, now) if searches else []
        kept_now = next((x for x in news if narrowed and not here.saved and x["query"] == follow.search_text(here)), None)
        if kept_now and from_this_site():
            store().looked(owner, kept_now["id"], now)
        fresh_since = kept_now["looked_at"] if kept_now else ""
        detail = None
        if chosen is not None:
            chosen["status"] = status_on(chosen, now)
            related, there_n = related_to(cat, chosen, me, saved, here)
            detail = view.detail(chosen, now, match.compare(chosen, me) if me else None, saved, related, [], there_n, cat.revisions(chosen["id"]), me, "", by_kept.get(chosen["id"]))
        got = places.understood(cat, here.q) if here.q else query.Read()
        dropped = [w for w in search.unknown_words(cat, got.words)] if got.words else []
        notes = view.told(got, here.ask, found.total, dropped, sum(bool(o.get("unstated")) for o in found.rows) if len(found.rows) < found.total else found.total if all(o.get("unstated") for o in found.rows) else 0) if not here.saved else []
        sorts = [(k, w) for k, w in search.SORTS.items() if (k != "relevance" or narrowed or me is not None) and (k != "fit" or sort == "fit") and (k != "goals" or me is not None and me.goals)]
        listed, silent = replace(here, pick=""), view.unstated_words(here)
        shown = [o if o.get("gone") else {**view.row(o, now, saved, chosen["id"] if chosen else "", "", bool(fresh_since) and o["first_seen"] > fresh_since),
                                          "href": view.picked(here, o["id"]), "note": by_kept.get(o["id"], {}).get("note", "") if here.saved else ""} for o in found.rows]
        near_rows = [] if here.saved else [{**view.row(o, now, saved, chosen["id"] if chosen else ""), "href": view.picked(here, o["id"]), "note": ""} for o in found.close]
        other_side = side("research", places.to_query(replace(here, pick="", saved=False)))
        pairs = lambda *drop: [(k, v) for k, v in places.pairs_of(listed) if k not in drop]  # noqa: E731
        coverage = cat.coverage()
        return framed(
            "work_discover.html", ready=True, csrf_token=csrf, here=here, here_query=places.to_query(here), list_query=places.to_query(listed), picked=pick is not None, lost=bool(here.pick) and pick is None,
            total=found.total if not here.saved else len(found.rows), rows=shown, groups=view.by_stage(shown, STAGES, {k: x["stage"] for k, x in by_kept.items()}) if here.saved else
            view.by_step(shown, {o["id"]: bool(o.get("step")) for o in found.rows}, found.steps, found.total, [BY_KEY[k].label for k in me.goals]) if sort == "goals" and me is not None else [{"label": "", "rows": shown}],
            detail=detail, filters=view.filters(found, here), chips=[] if here.saved else view.chips(here), unstated=found.unstated if not here.saved else 0, unstated_words=silent,
            narrowed=narrowed, sort=sort, other_side=other_side, jobs_n=sum(s != "closed" and ix.rows[i]["source"] != "grants_gov" for i, s in ix.status(now).items()),
            org=view.organization(ix, here.ask.org, now, listed) if here.ask.org and not here.saved else None,
            any_field=0 if here.saved or sum(o["takes_any"] for o in found.close) >= found.any_field else found.any_field,   # already among the near ones
             any_field_on=here.ask.any_field, any_field_query=places.to_query(replace(listed, ask=replace(here.ask, any_field=not here.ask.any_field))),
            unstated_query=places.to_query(replace(listed, ask=replace(here.ask, unstated=not here.ask.unstated))),
            close=near_rows, wider=[] if found.total or found.close or here.saved else [(w.words, w.count, places.to_query(replace(listed, ask=w.ask))) for w in search.wider(cat, here.ask, now)],
            near=[(BY_KEY[k].label, places.to_query(places.Place(search.Ask(about=(k,))))) for k in (search.near_topics(here.ask) if found.total < 8 and not here.saved else [])],
            notes=notes, not_covered=got.not_covered, sorts=sorts, within=places.WITHIN, hidden=pairs("q", "n"), kept_for_filters=[(k, v) for k, v in pairs("n") if k in ("q", "about", "any", "words", "place", "org", "prefer", "sort", "read")],
            sort_kept=pairs("n", "sort"), more_query=places.to_query(replace(here, ask=replace(here.ask, n=here.ask.n + search.PAGE))) if found.total > len(found.rows) and here.ask.n < places.MAX_ROWS and not here.saved else "",
            prefs=prefs, me=profile_, level=level_asked(prefs, has_resume, owner) if me is not None else None, matching=me is not None, has_resume=has_resume, my_skills=view.in_order(profile_.skills), goals=[BY_KEY[k].label for k in profile_.goals],
            saved_n=len(kept), coverage=coverage, coverage_rows=[(x.name, f"{coverage['by_source'].get(x.key, 0):,}") for x in sources.SOURCES if x.decision in ("approved", "restricted")], open_n=search.alive(cat, now),
            sources=sources.SOURCES, day=view.day, notice=session.pop("discover_notice", None), example=example(cat, now), stages=STAGES, searches=news, kept_now=kept_now, fresh=kept_now["new"] if kept_now else 0,
            news=[x for x in news if x["new"] and x is not kept_now][:3] if not here.saved else [], closing=[{**c, "when": view.when(c["days"])} for c in follow.closing(cat, kept, now)][:2],
            elsewhere="undergraduate" in here.ask.filters.get("career", ()) or "internship" in here.ask.filters.get("type", ()) and len(here.ask.filters["type"]) == 1)

    def business_side(owner: str, cat: Catalog | None) -> Any:
        now, mine = today(), business(owner)
        everything = biz.items(mine["leads"], mine["requests"], biz.small_business_funding(cat, now) if cat is not None else [], now)
        look = biz.from_pairs(request.args.items(multi=True), everything)
        text = lambda x: urlencode(biz.pairs_of(x))  # noqa: E731
        if request.args.get("go"):
            return redirect(f"{url_for('work_discover')}?{text(look)}", 302)
        asked_for = bool(look.q or look.pick or look.filters)
        grants = 0 if asked_for else sum(i["kind"] == "funding" for i in everything)
        found = biz.run([i for i in everything if i["kind"] != "funding"] if grants else everything, look)
        pick = next((i for i in everything if i["id"] == look.pick), None)
        chosen, detail = pick or (found.rows[0] if found.rows else None), None
        if chosen is not None:
            detail = biz.detail(chosen)
            lead_url = url_for("work_outreach_lead", prospect_id=chosen["lead_id"]) if chosen["lead_id"] else ""
            site = {"href": chosen["url"], "words": "Their website", "out": True} if chosen["url"] else None
            detail["main"] = ({"href": lead_url, "words": chosen["step"]["button"] if chosen["step"]["needs"] else "Open this lead", "out": False} if chosen["kind"] == "lead" else
                              {"href": chosen["url"] or url_for("work_outreach_proposal_match"), "words": "Read the posting" if chosen["kind"] == "request" else "Official notice", "out": bool(chosen["url"])})
            detail["other"] = site if chosen["kind"] == "lead" else {"href": url_for("work_outreach_proposal_match"), "words": "Open Proposals", "out": False} if chosen["kind"] == "request" else {
                "href": f"{url_for('work_discover')}?for=research&first=sbir&applicant=small_business&id={chosen['record']['id']}", "words": "Who can apply, steps and Save", "out": False}
            detail["known"] = [(k, v) for k, v in (("Your service", chosen["service"]), ("Email", chosen["email"]), ("Contact", chosen["person"]), ("Phone", ", ".join(chosen["phones"][:2]))) if v]
            detail["from_words"] = f"Found by your search on {detail['added']}." if detail["added"] else f"Found on {detail['found_on']}." if detail.get("found_on") else ""
            if chosen["kind"] == "funding":
                detail["fit"] = None
                detail["known"] = [("From", chosen["org"]), ("Award", chosen["pay"])] if chosen["pay"] else [("From", chosen["org"])]
                w = view.who(chosen["record"])
                detail["quotes"] = [{"head": w["words"], "quote": w["quote"], "url": ""}] if w and w["quote"] else []
        listed = replace(look, pick="")
        other_side = side("business", urlencode([(k, v) for k, v in biz.pairs_of(listed) if k != "for"]))
        pairs = lambda *drop: [(k, v) for k, v in biz.pairs_of(listed) if k not in drop]  # noqa: E731
        rows = [{**biz.row(i, chosen["id"] if chosen else ""), "href": text(replace(look, pick=i["id"]))} for i in found.rows]
        filters = [{"key": k, "label": label, "open": is_open or any(o.chosen for o in found.facets[k]), "first": [o for n, o in enumerate(found.facets[k]) if n < view.ROWS_OPEN or o.chosen],
                    "rest": [o for n, o in enumerate(found.facets[k]) if n >= view.ROWS_OPEN and not o.chosen]} for k, label, _, is_open in biz.FACETS if found.facets[k]]
        chips = ([{"words": f"\u201c{look.q}\u201d", "href": text(biz.without(look, "q"))}] if look.q else []) + [
            {"words": o.label, "href": text(biz.without(look, k, o.value))} for k, *_ in biz.FACETS for o in found.facets[k] if o.chosen]
        return framed("work_discover_business.html", look=look, total=found.total, rows=rows, detail=detail, picked=pick is not None, filters=filters, chips=chips, sorts=list(biz.SORTS.items()), hidden=pairs("q", "n"),
                      kept_for_filters=pairs("n", *(k for k, *_ in biz.FACETS)), sort_kept=pairs("n", "sort"), list_query=text(listed), any_items=any(i["kind"] != "funding" for i in everything) or asked_for, funding_n=grants, other_side=other_side, services=mine["services"],
                      more_query=text(replace(look, n=look.n + search.PAGE)) if found.total > len(found.rows) and look.n < biz.MAX_ROWS else "")

    def waiting(owner: str) -> dict[str, Any] | None:
        """For Home and Today: what is new in the searches this person keeps, and saved ones about to close. None when nothing is, or
        when a file cannot be read: Home never fails because of Discover."""
        try:
            return _waiting(owner)
        except (sqlite3.Error, OSError):
            logging.getLogger(__name__).exception("Discover's news could not be read")
            return None

    def _waiting(owner: str) -> dict[str, Any] | None:
        cat = catalog()
        if cat is None or not owner:
            return None
        now, base = today(), url_for("work_discover")
        news = [x for x in follow.whats_new(cat, store().searches(owner), now) if x["new"]]
        soon = follow.closing(cat, store().saved(owner), now)
        lines = [{"words": f"{x['new']} new in {x['name']}", "href": f"{base}?{x['query']}"} for x in news] + [{"words": f"{c['title']} closes {view.when(c['days'])}", "href": f"{base}?saved=1&id={c['id']}"} for c in soon]
        return {"n": len(lines), "lines": lines[:3], "href": lines[0]["href"]} if lines else None
    app.extensions["discover_waiting"] = waiting

    @app.post("/work/discover/save", endpoint="work_discover_save")
    def work_discover_save() -> Any:
        owner, oid = post_guard(), str(request.form.get("id") or "")[:40]
        if request.form.get("op") == "unsave":
            store().unsave(owner, oid)
            tell("Removed from saved. Its note is kept for 30 days.", to="work_discover_save", op="save", id=oid)
        else:
            cat = catalog()
            o = cat.get(oid) if cat is not None else None
            if o is None:
                tell("That opportunity is no longer in the list, so it was not saved.")
            elif not store().save(owner, o):
                tell("You have 500 saved. Remove one to save another.")
            else:
                tell("Saved.")
        return back()

    @app.post("/work/discover/matching", endpoint="work_discover_matching")
    def work_discover_matching() -> Any:
        owner = post_guard()
        op, key = request.form.get("op"), str(request.form.get("key") or "")
        if op in ("on", "off"):
            store().change_prefs(owner, lambda p: replace(p, matching=op == "on"))
        elif op == "level_ok":   # "yes, that is my level": follow the résumé from here on, as it reads today
            read = profile.from_resume(resume_text(owner), today=today())
            if not read.level_sure or str(request.form.get("reading") or "") != read.reading:
                abort(400)
            store().change_prefs(owner, lambda p: replace(p, degree="", student="", subject="", study="", level_read=read.reading))
            tell("Thank you. Matching uses this level.")
        elif op == "remove" and key in BY_KEY:
            store().change_prefs(owner, lambda p: replace(p, removed=(*p.removed, key), added=tuple(k for k in p.added if k != key)))
            tell(f"{BY_KEY[key].label} removed.", undo=key)
        elif op in ("restore", "add") and key in BY_KEY:
            in_resume = key in profile.from_resume(resume_text(owner), today=today()).skills
            store().change_prefs(owner, lambda p: replace(p, removed=tuple(k for k in p.removed if k != key), added=p.added if in_resume else (*p.added, key)))
            tell(f"{BY_KEY[key].label} added back.") if op == "restore" else tell(f"{BY_KEY[key].label} added to your skills.", undo=key, undo_op="remove")
        else:
            abort(400)
        return back()

    @app.post("/work/discover/searches", endpoint="work_discover_searches")
    def work_discover_searches() -> Any:
        owner, op = post_guard(), request.form.get("op")
        if op == "drop":
            number = str(request.form.get("search") or "")
            kept = next((s for s in store().searches(owner) if str(s["id"]) == number), None)
            if kept and store().drop_search(owner, kept["id"]):
                tell("Search removed.", to="work_discover_searches", op="keep", search_query=kept["query"])
        elif op == "keep":
            p = places.from_query(request.form.get("search_query") or request.form.get("back"))
            text = follow.search_text(p)
            if text and not store().keep_search(owner, follow.name_for(p), text, today()):
                tell(f"You have {MAX_SEARCHES} saved searches. Remove one on Saved to add another.")
            elif text:
                tell("Search saved. New results show here and on Home.")
        else:
            abort(400)
        return back()

    @app.post("/work/discover/progress", endpoint="work_discover_progress")
    def work_discover_progress() -> Any:
        owner = post_guard()
        stage = str(request.form.get("stage") or "")
        done = store().set_stage(owner, str(request.form.get("id") or "")[:40], stage, str(request.form.get("note") or ""))
        tell("Saved." if done else "That one is not in your saved list, so nothing was changed.")
        return back()

    @app.post("/work/discover/resume", endpoint="work_discover_resume")
    def work_discover_resume() -> Any:
        """A first résumé, given here: a file read on this server and dropped, or pasted text. Kept where the résumé page keeps it, so
        there is one résumé. Someone who has one changes it there."""
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        from gambit.outreach.resume_upload import MAX_UPLOAD_BYTES, UploadRefused, read_upload
        owner = post_guard()
        text, problem = given_resume()
        if problem or not text:
            return you_page(owner, 400, error=problem or "Choose a file, or paste the text of your résumé.", typed=text)
        return take_resume(owner, text)

    def given_resume() -> tuple[str, str]:
        """(the text of a résumé sent with this form, what was wrong with it). Both empty when none was sent."""
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        from gambit.outreach.resume_upload import MAX_UPLOAD_BYTES, UploadRefused, read_upload
        text, upload = str(request.form.get("resume") or ""), request.files.get("file")
        if upload is not None and upload.filename:
            try:
                return read_upload(str(upload.filename), upload.stream.read(MAX_UPLOAD_BYTES + 1), MAX_RESUME_CHARS), ""
            except UploadRefused as refused:
                return "", refused.message
            finally:
                upload.close()
        if len(text) > MAX_RESUME_CHARS:
            return text[:MAX_RESUME_CHARS], f"Paste up to {MAX_RESUME_CHARS:,} characters."
        return (text, "") if text.strip() else ("", "")

    def take_resume(owner: str, text: str) -> Any:
        """Keep a first résumé with whatever was ticked beside it, turn matching on, and say what was read."""
        if not add_resume(owner, text):
            tell("You already have a résumé here. Change it on the résumé page.")
            return redirect(url_for("work_discover_you"), 303)
        read = profile.from_resume(text, today=today())
        ticked = tuple(k for k in request.form.getlist("skill") if k in BY_KEY and k not in {**read.skills, **read.fields})
        store().change_prefs(owner, lambda p: replace(p, matching=True, added=tuple(dict.fromkeys((*p.added, *ticked))), goals=tuple(request.form.getlist("goal")) or p.goals,
                                                      degree=str(request.form.get("degree") or p.degree), student=str(request.form.get("student") or p.student),
                                                      **subjects_given(read, first=True), level_read=read.reading if request.form.get("degree") or request.form.get("student") else p.level_read))
        names = [BY_KEY[k].label for k in read.skills]
        if not names and not ticked:
            tell("We could not find your skills in this résumé. Tick them below.")
            return redirect(url_for("work_discover_you"), 303)
        tell(f"We read {len(names)} skill{'' if len(names) == 1 else 's'} from your résumé. Remove any that are wrong." if names else "Your résumé and skills are saved.")
        return redirect(url_for("work_discover", **{"for": "research"}), 303)

    def subjects_given(read: profile.Profile, first: bool = False) -> dict[str, str]:
        """What the person says their degree is in and what they study: kept only when it is not what the résumé already says."""
        out = {}
        for name, done in (("subject", True), ("study", False)):
            if name in request.form:
                typed, theirs = " ".join(str(request.form[name]).split())[:MAX_SUBJECT], read.subject_now(done)
                out[name] = typed if first else "" if typed.lower() == theirs.lower() else typed or profile.NONE   # emptied by hand: say none
        return out

    @app.get("/work/discover/you", endpoint="work_discover_you")
    def work_discover_you() -> Any:
        return you_page(guard())

    def you_page(owner: str, status: int = 200, error: str = "", typed: str = "") -> Any:
        from gambit.outreach.resume_reader import MAX_RESUME_CHARS
        csrf = ensure_csrf()
        prefs, mine, has_resume = who(owner)
        read = profile.from_resume(resume_text(owner), today=today()) if has_resume else profile.Profile()
        found = {**read.skills, **read.fields, **{k: v for k, v in {**mine.skills, **mine.fields}.items() if v == profile.ADDED}}
        return framed("work_discover_you.html", status, goals_on=goals_on(), error=error, typed=typed, max_chars=MAX_RESUME_CHARS, csrf_token=csrf, prefs=prefs, has_resume=has_resume, groups=view.skill_groups(found, prefs.removed), found=found,
                      fields=[(t.key, t.label, t.key in prefs.goals) for t in DISCIPLINES], degrees=[("", "Use my résumé" if has_resume else "Choose"), *((k, v) for k, v in DEGREES.items())],
                      levels=_LEVELS if has_resume else (("", "Choose"), *_LEVELS[1:]), level_words=view.level_words(read) if read.level_sure else "", level_quote=read.level_quote, level_sure=read.level_sure, subject=mine.subject_now(True), study=mine.subject_now(False), notice=session.pop("discover_notice", None))

    @app.post("/work/discover/you", endpoint="work_discover_you_save")
    def work_discover_you_save() -> Any:
        owner = post_guard()
        text = resume_text(owner)
        if not text:
            given, problem = given_resume()
            if problem:
                return you_page(owner, 400, error=problem, typed=given)
            if given:
                return take_resume(owner, given)
            if not any(request.form.get(k) for k in ("skill", "goal", "degree", "student", "subject", "study")) and store().prefs(owner) == EMPTY_PREFS:
                return you_page(owner, 400, error="Choose a file, paste your résumé, or tick a skill below. Nothing was saved.")
        read = profile.from_resume(text, today=today()) if text else profile.Profile()
        known, ticked = {**read.skills, **read.fields}, [k for k in request.form.getlist("skill") if k in BY_KEY]
        old = store().prefs(owner)
        store().set_prefs(owner, Prefs(True if not text or old.matching or ticked else old.matching, tuple(k for k in known if k not in ticked), tuple(k for k in ticked if k not in known),
                                       tuple(request.form.getlist("goal")) if goals_on() else old.goals, str(request.form.get("degree") or ""), str(request.form.get("student") or ""), **subjects_given(read), level_read=read.reading))
        odd = [w for k in ("subject", "study") if (w := " ".join(str(request.form.get(k) or "").split())) and not degrees.areas(degrees.fields_of(w), w)]
        tell(f"Saved. We do not know the subject \u201c{odd[0][:60]}\u201d, so it is shown and not compared." if odd else "Saved. Matching now uses this.")
        return redirect(url_for("work_discover", **{"for": "research"}), 303)


def catalog_opener(path: Callable[[], Any]) -> Callable[[], Catalog | None]:
    """The catalogue when its file is there, else None; a file built later is picked up without a restart."""
    def get() -> Catalog | None:
        where = path()
        try:
            return Catalog.reader(where) if where else None
        except CatalogMissing:
            return None
    return get
