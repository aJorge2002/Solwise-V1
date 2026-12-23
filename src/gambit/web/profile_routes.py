"""Business profile pages (2026-12-19): your business, its services, customer suggestions, supporting facts and the
search set up from them. Registered by ``register_outreach_routes`` with its own helpers, so these pages keep every
Leads rule: a verified user, CSRF and same origin on every POST, no-store pages, owner-scoped reads and writes.

No page load searches, fetches or loads a model. Suggestions by words are worked out on the page (pure, small);
suggestions by meaning, a search for businesses and a search for proposal requests each start only from a press."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from flask import redirect, request, session, url_for

log = logging.getLogger(__name__)

PROFILE_ENDPOINTS = (
    "work_outreach_profile", "work_outreach_profile_setup", "work_outreach_profile_edit", "work_outreach_profile_save",
    "work_outreach_profile_delete", "work_outreach_profile_service_new", "work_outreach_profile_service",
    "work_outreach_profile_service_save", "work_outreach_profile_service_status", "work_outreach_profile_customers",
    "work_outreach_profile_decide", "work_outreach_profile_meaning", "work_outreach_profile_facts",
    "work_outreach_profile_fact_add", "work_outreach_profile_fact_approve", "work_outreach_profile_fact_edit",
    "work_outreach_profile_find", "work_outreach_profile_find_prospects", "work_outreach_profile_save_search",
    "work_outreach_profile_results", "work_outreach_profile_import", "work_outreach_profile_find_preview",
    "work_outreach_profile_website_read", "work_outreach_profile_website_save")

STALE = ("Your profile changed in another tab or window after this page was opened, so nothing was saved. Your "
         "entries are below: check them against the current profile and save again.")
VERIFY_WORDS = re.compile(r"\b(licen[cs]e[sd]?|certif\w*|insured|insurance|bonded|accredit\w*|registered)\b", re.I)
MAX_RUN_COUNT = 25


def overrides_from(form: Any) -> dict[str, Any]:
    """"Use for this search" settings from the search form: only the ones the user turned on."""
    out: dict[str, Any] = {}
    if form.get("override_areas"):
        out["areas"] = str(form.get("search_areas") or "")
    if form.get("override_sizes"):
        out["sizes"] = form.getlist("search_sizes")
        out["size_rule"] = str(form.get("search_size_rule") or "")
    if form.get("override_categories"):
        out["categories"] = form.getlist("search_categories")
    return out


def register_profile_routes(app: Any, *, guard: Callable[[], str], post_guard: Callable[[], str], framed: Callable[..., Any],
                            flash: Callable[[str], None], ensure_csrf: Callable[[], str], store: Callable[[], Any],
                            profile_store: Callable[[], Any], resume_store: Callable[[], Any],
                            launch_run: Callable[..., int | None], match_encoder: Callable[[], dict[str, Any]],
                            found_store: Callable[[], Any], max_facts: int) -> None:
    from gambit.outreach import business_profile as bp
    from gambit.outreach import buyer_recommend as rec

    @app.template_global("own_type_search")
    def own_type_search(name: str) -> dict[str, Any]:
        """2026-12-19: how one of the owner's own customer types is searched, said the same way on every page."""
        s = rec.custom_search(name)
        alt = [rec.category_label(k) for k in s.alternatives]
        if s.searchable:
            return {"searchable": True, "text": f'Searched by business name: listings whose names include "{s.terms[0]}". '
                                               "Businesses without those words in their name are not found."}
        return {"searchable": False, "text": f"Cannot be searched: {s.reason}." + (
            f" Try {', '.join(alt)} under All customer types." if alt else " Choose a type under All customer types.")}

    @app.template_filter("profile_when")
    def profile_when(value: Any) -> str:
        """A stored UTC time in the owner's words and Pacific time, as the rest of Solwise shows times."""
        from gambit.web.messaging_routes import when_text
        return when_text(str(value or "").rstrip("Z"))

    @app.template_filter("labels")
    def labels(keys: Any, names: Any) -> list[str]:
        """Display names for keys: from a {key: label} map or a {key: object with .label} map; unknown keys drop."""
        out = []
        for k in keys or []:
            v = names.get(k) if hasattr(names, "get") else None
            if v is not None:
                out.append(v if isinstance(v, str) else str(getattr(v, "label", k)))
        return out

    def notice() -> str | None:
        return session.pop("outreach_notice", None)

    def common(owner: str) -> dict[str, Any]:
        profile = profile_store().profile(owner)
        services = profile_store().services(owner)
        sender = store().sender(owner) or {}
        return {"page": "work", "profile": profile, "services": services, "active": [s for s in services if s["status"] == "active"],
                "sender": sender, "bp": bp, "rec": rec, "revision": profile["revision"] if profile else 0,
                "facts": facts_view(sender), "notice": notice()}

    def facts_view(sender: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for f in sender.get("facts") or []:
            if not isinstance(f, dict) or not str(f.get("text") or "").strip():
                continue
            out.append({"id": str(f.get("id") or ""), "text": str(f["text"]), "approved": f.get("approved") is True,
                        "resume": f.get("source") == "resume",
                        "unverified_claim": bool(VERIFY_WORDS.search(str(f["text"])))})
        return out

    def revision_of(form: Any) -> int | None:
        raw = str(form.get("revision") or "").strip()
        return int(raw) if raw.isdigit() else None

    def keep_form(form: Any) -> dict[str, Any]:
        return {k: (form.getlist(k) if len(form.getlist(k)) > 1 else form.get(k)) for k in form.keys() if k != "csrf"}

    # ------------------------------------------------------------------------------------------------ overview
    @app.get("/work/outreach/profile", endpoint="work_outreach_profile")
    def work_outreach_profile() -> Any:
        owner = guard()
        ensure_csrf()
        values = common(owner)
        values["gaps"] = bp.missing(values["profile"], values["services"], values["sender"])
        values["legacy_service"] = legacy_service(values["sender"]) if not values["services"] else ""
        values["coverage"] = coverage_notes(values["profile"], values["active"])
        values["last_prospects"] = profile_store().last_search(owner, "prospects")
        values["last_posted"] = profile_store().last_search(owner, "posted")
        return framed("work_outreach_profile.html", **values)

    def legacy_service(sender: dict[str, Any]) -> str:
        """The service an owner saved on Leads before profiles existed (only when they pressed Save on it)."""
        prof = sender.get("profile") if isinstance(sender.get("profile"), dict) else {}
        return str(prof.get("service") or "").strip() if prof.get("confirmed") is True else ""

    def coverage_notes(profile: dict[str, Any] | None, active: list[dict[str, Any]]) -> list[str]:
        p = profile or {}
        out = []
        if p.get("reach") in ("national", "international"):
            out.append("You can work " + ("anywhere in the country" if p["reach"] == "national" else "internationally") +
                       ". Searches for businesses use Solwise's business list, which covers the western United States "
                       "for now; proposal requests come from the sources listed on the search page.")
        if "household" in ((p.get("customers") or {}).get("types") or []):
            out.append("Households: Solwise does not build lists of households to contact. Proposal requests from "
                       "households can still match when a source lists them.")
        cats = {k for s in active for k in s.get("categories") or []} | set((p.get("customers") or {}).get("categories") or [])
        unsearchable = sorted(rec.category_label(k) for k in cats if k in rec.categories() and not rec.categories()[k].searchable)
        if unsearchable:
            out.append("Not in the business list yet, so found only through proposal requests: " + ", ".join(unsearchable) + ".")
        return out

    # ------------------------------------------------------------------------------------------------ setup and editing
    def website_from(form: Any) -> str | None:
        from gambit.outreach.site_suggest import clean_website
        if "website" not in form:
            return None
        try:
            return clean_website(form.get("website"))
        except ValueError as bad:
            raise bp.ProfileError(str(bad)) from None

    @app.post("/work/outreach/profile/setup", endpoint="work_outreach_profile_setup")
    def work_outreach_profile_setup() -> Any:
        """The short first setup: what you do, your first service, who you want, where, which opportunities."""
        owner = post_guard()
        f = request.form
        try:
            profile = bp.clean_profile({"about": f.get("about"), "areas": f.get("areas"), "reach": f.get("reach"),
                                        "opportunities": f.get("opportunities"), "types_sent": "1",
                                        "customer_types": f.getlist("customer_types"), "delivery_sent": "1",
                                        "delivery": f.getlist("delivery"), "provider_type": f.get("provider_type"),
                                        "team_size": f.get("team_size")},
                                       profile_store().profile(owner))
            service = bp.clean_service({"name": f.get("service_name"), "description": f.get("service_description"),
                                        "inherit_delivery": "1", "inherit_areas": "1", "inherit_sizes": "1",
                                        "inherit_value": "1"}) if str(f.get("service_name") or "").strip() else None
            website = website_from(f)
            expected = revision_of(f)
            rev = profile_store().save_profile(owner, profile, expected=expected)
            if website and website != (store().sender(owner) or {}).get("website", ""):
                store().save_website(owner, website)
            sid = ""
            if service is not None:
                sid, rev = profile_store().add_service(owner, service, expected=rev)
        except bp.ProfileError as error:
            return setup_again(owner, str(error), f)
        except bp.StaleProfile:
            return setup_again(owner, STALE, f)
        flash("Profile saved. Choose the customers you want to reach." if sid else "Profile saved.")
        return redirect(url_for("work_outreach_profile_customers", service_id=sid) if sid else url_for("work_outreach_profile"), 303)

    def setup_again(owner: str, error: str, form: Any) -> Any:
        values = common(owner)
        values.update(gaps=[], legacy_service="", coverage=[], errors=[error], form=keep_form(form),
                      last_prospects=None, last_posted=None)
        return framed("work_outreach_profile.html", **values), 400

    @app.post("/work/outreach/profile/import", endpoint="work_outreach_profile_import")
    def work_outreach_profile_import() -> Any:
        """Start a profile from the service saved on Leads. Only that service's name is carried over: no customer,
        area or other preference is guessed for an existing user."""
        owner = post_guard()
        name = legacy_service(store().sender(owner) or {})
        if not name:
            flash("There is no saved Leads service to start from. Describe your business below.")
            return redirect(url_for("work_outreach_profile"), 303)
        try:
            rev = profile_store().save_profile(owner, profile_store().profile(owner) or bp.blank_profile(), expected=revision_of(request.form))
            sid, _ = profile_store().add_service(owner, bp.clean_service({"name": name[:120], "description": name,
                                                                          "inherit_delivery": "1", "inherit_areas": "1",
                                                                          "inherit_sizes": "1", "inherit_value": "1"}),
                                                 expected=rev)
        except bp.StaleProfile:
            flash(STALE)
            return redirect(url_for("work_outreach_profile"), 303)
        flash("Started your profile with the service you saved on Leads. Nothing else was assumed: add who you want and "
              "where you work.")
        return redirect(url_for("work_outreach_profile_service", service_id=sid), 303)

    @app.get("/work/outreach/profile/edit", endpoint="work_outreach_profile_edit")
    def work_outreach_profile_edit() -> Any:
        owner = guard()
        ensure_csrf()
        values = common(owner)
        values.update(form=None, errors=[], section=request.args.get("section", ""))
        return framed("work_outreach_profile_edit.html", **values)

    @app.post("/work/outreach/profile/save", endpoint="work_outreach_profile_save")
    def work_outreach_profile_save() -> Any:
        owner = post_guard()
        f = request.form
        try:
            current = profile_store().profile(owner)
            profile = bp.clean_profile(f, current)
            website = website_from(f)
            profile_store().save_profile(owner, profile, expected=revision_of(f))
            if website is not None and website != (store().sender(owner) or {}).get("website", ""):
                store().save_website(owner, website)
        except (bp.ProfileError, bp.StaleProfile) as error:
            values = common(owner)
            values.update(form=keep_form(f), errors=[STALE if isinstance(error, bp.StaleProfile) else str(error)],
                          section=str(f.get("section") or ""))
            return framed("work_outreach_profile_edit.html", **values), 409 if isinstance(error, bp.StaleProfile) else 400
        flash("Business profile saved. Searches you start from now use it; earlier results keep the settings they used.")
        return redirect(url_for("work_outreach_profile"), 303)

    @app.post("/work/outreach/profile/delete", endpoint="work_outreach_profile_delete")
    def work_outreach_profile_delete() -> Any:
        owner = post_guard()
        if request.form.get("confirm") != "delete":
            flash("Type delete to confirm. Nothing was removed.")
            return redirect(url_for("work_outreach_profile_edit"), 303)
        profile_store().delete_profile(owner)
        flash("Business profile and services removed. Your sender details, approved facts, searches and drafts were kept.")
        return redirect(url_for("work_outreach_profile"), 303)

    # ------------------------------------------------------------------------------------------------ services
    @app.get("/work/outreach/profile/services/new", endpoint="work_outreach_profile_service_new")
    def work_outreach_profile_service_new() -> Any:
        owner = guard()
        ensure_csrf()
        values = common(owner)
        values.update(service=None, form=None, errors=[])
        return framed("work_outreach_profile_service.html", **values)

    @app.get("/work/outreach/profile/services/<service_id>", endpoint="work_outreach_profile_service")
    def work_outreach_profile_service(service_id: str) -> Any:
        owner = guard()
        ensure_csrf()
        values = common(owner)
        service = next((s for s in values["services"] if s["id"] == service_id), None)
        if service is None:
            flash("That service was not found.")
            return redirect(url_for("work_outreach_profile"), 303)
        values.update(service=service, form=None, errors=[])
        return framed("work_outreach_profile_service.html", **values)

    @app.post("/work/outreach/profile/services/save", endpoint="work_outreach_profile_service_save")
    def work_outreach_profile_service_save() -> Any:
        owner = post_guard()
        f = request.form
        sid = str(f.get("service_id") or "")
        old = profile_store().service(owner, sid) if sid else None
        if sid and old is None:
            flash("That service no longer exists. Nothing was saved.")
            return redirect(url_for("work_outreach_profile"), 303)
        try:
            service = bp.clean_service(f, old)
            expected = revision_of(f)
            if old is None:
                if profile_store().profile(owner) is None:
                    expected = profile_store().save_profile(owner, bp.blank_profile(), expected=expected)
                sid, _ = profile_store().add_service(owner, service, expected=expected)
                flash("Service added. Here are the customers who commonly buy it.")
                return redirect(url_for("work_outreach_profile_customers", service_id=sid), 303)
            profile_store().update_service(owner, sid, service, expected=expected)
        except (bp.ProfileError, bp.StaleProfile) as error:
            values = common(owner)
            values.update(service=old, form=keep_form(f), errors=[STALE if isinstance(error, bp.StaleProfile) else str(error)])
            return framed("work_outreach_profile_service.html", **values), 409 if isinstance(error, bp.StaleProfile) else 400
        flash("Service saved. Drafts already written keep their wording; new searches use this.")
        return redirect(url_for("work_outreach_profile"), 303)

    @app.post("/work/outreach/profile/services/<service_id>/status", endpoint="work_outreach_profile_service_status")
    def work_outreach_profile_service_status(service_id: str) -> Any:
        owner = post_guard()
        status = "archived" if request.form.get("action") == "archive" else "active"
        try:
            profile_store().set_status(owner, service_id, status, expected=revision_of(request.form))
        except bp.StaleProfile:
            flash(STALE)
            return redirect(url_for("work_outreach_profile"), 303)
        except bp.ProfileError as error:
            flash(str(error))
            return redirect(url_for("work_outreach_profile"), 303)
        flash("Service archived: new searches leave it out, and past results and drafts keep it." if status == "archived"
              else "Service restored: new searches can use it again.")
        return redirect(url_for("work_outreach_profile"), 303)

    # ------------------------------------------------------------------------------------------------ suggestions
    def customers_view(owner: str, service_id: str, *, encoder: Any = None, meaning_note: str = "") -> Any:
        values = common(owner)
        service = next((s for s in values["services"] if s["id"] == service_id), None)
        if service is None:
            flash("That service was not found.")
            return redirect(url_for("work_outreach_profile"), 303)
        c = (values["profile"] or {}).get("customers") or {}
        found = rec.suggest(service["name"], bp.service_text(service), excluded=c.get("exclude_categories") or [],
                            dismissed=profile_store().dismissed(owner, service_id), chosen=service.get("categories") or [],
                            customer_types=c.get("types") or [], encoder=encoder,
                            avoid=[service.get("excluded") or "", *(service.get("exclude_words") or []),
                                   *(c.get("exclude_words") or [])])
        values.update(service=service, found=found, meaning_note=meaning_note, chosen=[
            rec.categories()[k] for k in service.get("categories") or [] if k in rec.categories()],
            catalog=rec.all_categories(), excluded_keys=set(c.get("exclude_categories") or []))
        return framed("work_outreach_profile_customers.html", **values)

    @app.get("/work/outreach/profile/services/<service_id>/customers", endpoint="work_outreach_profile_customers")
    def work_outreach_profile_customers(service_id: str) -> Any:
        owner = guard()
        ensure_csrf()
        return customers_view(owner, service_id)

    @app.post("/work/outreach/profile/services/<service_id>/meaning", endpoint="work_outreach_profile_meaning")
    def work_outreach_profile_meaning(service_id: str) -> Any:
        """More suggestions by meaning, with the local model (on this press only; nothing leaves the server)."""
        owner = post_guard()
        ensure_csrf()
        got = match_encoder()
        encoder = got.get("encoder")
        note = ("Also compared by meaning with Solwise's local model. Nothing was sent anywhere." if encoder is not None
                else "Comparing by meaning is not available on this server right now"
                     + (f" ({got.get('encoder_note')})" if got.get("encoder_note") else "") + ". Suggestions use words only.")
        return customers_view(owner, service_id, encoder=encoder, meaning_note=note)

    @app.post("/work/outreach/profile/services/<service_id>/decide", endpoint="work_outreach_profile_decide")
    def work_outreach_profile_decide(service_id: str) -> Any:
        owner = post_guard()
        f = request.form
        decision = str(f.get("decision") or "")
        if decision in ("custom", "remove_custom"):
            return own_type(owner, service_id, decision, f)
        keys = [k for k in f.getlist("category") if k in rec.categories()][:24]
        if decision not in ("accept", "dismiss", "restore", "exclude", "remove") or not keys:
            flash("Choose at least one customer type first. Nothing was changed.")
            return redirect(url_for("work_outreach_profile_customers", service_id=service_id), 303)
        try:
            rev = revision_of(f)
            for key in keys:
                rev = profile_store().decide(owner, service_id, key, decision, expected=rev)
        except bp.StaleProfile:
            flash(STALE)
            return redirect(url_for("work_outreach_profile_customers", service_id=service_id), 303)
        except bp.ProfileError as error:
            flash(str(error))
            return redirect(url_for("work_outreach_profile"), 303)
        names = ", ".join(rec.category_label(k) for k in keys[:3]) + (f" and {len(keys) - 3} more" if len(keys) > 3 else "")
        flash({"accept": f"Added to this service's customers: {names}.", "dismiss": f"Hidden: {names}. You can restore it below.",
               "restore": f"Shown again: {names}.", "exclude": f"Excluded from every search: {names}.",
               "remove": f"Removed from this service's customers: {names}."}[decision])
        return redirect(url_for("work_outreach_profile_customers", service_id=service_id), 303)

    def own_type(owner: str, service_id: str, decision: str, f: Any) -> Any:
        """A customer type in the owner's words: the closest Solwise type when one clearly fits (said plainly, with how
        it was matched), else kept as the owner's own words. The local model is used only on this press."""
        back = redirect(url_for("work_outreach_profile_customers", service_id=service_id), 303)
        name = " ".join(str(f.get("custom_name") or "").split())[:80]
        service = profile_store().service(owner, service_id)
        if service is None:
            flash("That service was not found.")
            return redirect(url_for("work_outreach_profile"), 303)
        if not name:
            flash("Write the customer type first. Nothing was saved.")
            return back
        own = list(service.get("custom_categories") or [])
        cats = list(service.get("categories") or [])
        excluded = set(((profile_store().profile(owner) or {}).get("customers") or {}).get("exclude_categories") or [])
        if decision == "remove_custom":
            own = [x for x in own if x.lower() != name.lower()]
            message = f"Removed your customer type: {name}."
        else:
            found = rec.match_custom(name, match_encoder().get("encoder"))
            if found and found[0] in excluded:
                flash(f"The closest Solwise type, {rec.category_label(found[0])}, is excluded from every search. "
                      "Nothing was added.")
                return back
            tentative = ""
            if found and found[1] == "meaning":
                # A semantic guess cannot silently change the audience of future searches.
                tentative = (f' Worth exploring: {rec.category_label(found[0])} is close in meaning to "{name}". '
                             'Choose it under All customer types if it fits.')
                found = None
            if found:
                if found[0] not in cats:
                    if len(cats) >= 24:
                        flash("Remove a chosen type before adding another. Nothing was saved.")
                        return back
                    cats.append(found[0])
                how = {"named": "same name", "spelling": "spelled slightly differently", "meaning": "close in meaning"}[found[1]]
                message = (f'Added {rec.category_label(found[0])}, the closest Solwise customer type to "{name}" ({how}). '
                           "Remove it if it does not fit.")
            else:
                if name.lower() not in {x.lower() for x in own}:
                    if len(own) >= 12:
                        flash("Remove a custom type before adding another. Nothing was saved.")
                        return back
                    own.append(name)
                status = own_type_search(name)["text"]
                message = (f'Saved "{name}" as your own customer type for this service. {status} Proposal requests are '
                           "matched on your service's own words." + tentative)
        try:
            profile_store().update_service(owner, service_id, {**service, "categories": cats[:24], "custom_categories": own[:12]},
                                           expected=revision_of(f))
        except bp.StaleProfile:
            flash(STALE)
            return back
        flash(message)
        return back

    # ------------------------------------------------------------------------------------------------ the website
    @app.post("/work/outreach/profile/website/read", endpoint="work_outreach_profile_website_read")
    def work_outreach_profile_website_read() -> Any:
        """2026-12-19: read the owner's own website, on this press only, into suggestions to review. Saves nothing."""
        from gambit.automations.site_learning import NotLearned
        from gambit.outreach import site_suggest
        from gambit.outreach.sources import live_fetcher
        owner = post_guard()
        values = common(owner)
        website = str(values["sender"].get("website") or "")
        if not website:
            flash("Add your website under Edit business first. Nothing was read.")
            return redirect(url_for("work_outreach_profile_edit"), 303)
        try:
            found = site_suggest.read(app.config.get("PROFILE_SITE_FETCHER") or live_fetcher(), website)
        except NotLearned as stopped:
            flash(f"{stopped.reason} Nothing was saved.")
            return redirect(url_for("work_outreach_profile"), 303)
        values.update(found=found, website=website)
        return framed("work_outreach_profile_website.html", **values)

    @app.post("/work/outreach/profile/website/save", endpoint="work_outreach_profile_website_save")
    def work_outreach_profile_website_save() -> Any:
        """Only what the owner ticked: new services, specialties for one service, and facts saved Not approved."""
        owner = post_guard()
        f = request.form
        clip = lambda x, n: " ".join(str(x or "").split())[:n]   # noqa: E731
        services = [clip(x, 80) for x in f.getlist("service")][:5]
        specialties = [clip(x, 80) for x in f.getlist("specialty")][:10]
        facts = [clip(x, 240) for x in f.getlist("fact")][:8]
        target = str(f.get("specialty_service") or "")
        if not (services or specialties or facts):
            flash("Tick at least one suggestion first. Nothing was saved.")
            return redirect(url_for("work_outreach_profile"), 303)
        done: list[str] = []
        try:
            expected = revision_of(f)
            for name in [s for s in services if s]:
                _, expected = profile_store().add_service(owner, bp.clean_service(
                    {"name": name, "inherit_delivery": "1", "inherit_areas": "1", "inherit_sizes": "1", "inherit_value": "1"}),
                    expected=expected)
            if services:
                done.append(f"{len(services)} new service{'s' if len(services) != 1 else ''}")
            if specialties:
                svc = profile_store().service(owner, target) if target else None
                if svc is None or svc.get("status") != "active":
                    raise bp.ProfileError("Choose the service the specialties belong to.")
                have = list(svc.get("specialties") or [])
                svc = {**svc, "specialties": list(dict.fromkeys([*have, *[s for s in specialties if s]]))[:bp.MAX_LIST]}
                profile_store().update_service(owner, target, svc, expected=expected)
                done.append(f"{len(specialties)} specialt{'ies' if len(specialties) != 1 else 'y'} for {svc.get('name')}")
        except bp.StaleProfile:
            flash(STALE)
            return redirect(url_for("work_outreach_profile"), 303)
        except bp.ProfileError as error:
            flash(f"{error} Nothing else was saved." if not done else f"{error} Saved before that: {', '.join(done)}.")
            return redirect(url_for("work_outreach_profile"), 303)
        if facts:
            if store().sender(owner) is None:
                store().save_sender(owner, business_name="", sender_name="", postal_address="", reply_to="", facts=[],
                                    alternatives={})
            added: list[str] = []

            def add(saved: list[dict[str, Any]]) -> list[dict[str, Any]]:
                out = list(saved)
                for text in facts:
                    if text and len(out) < max_facts and not any(x.get("text") == text for x in out):
                        used = {int(x["id"][1:]) for x in out if str(x.get("id", "")).startswith("S") and x["id"][1:].isdigit()}
                        out.append({"id": f"S{max(used, default=0) + 1}", "text": text, "approved": False, "source": "website"})
                        added.append(text)
                return out
            store().edit_sender_facts(owner, add)
            left = len([x for x in facts if x]) - len(added)
            done.append(f"{len(added)} fact{'s' if len(added) != 1 else ''} saved Not approved"
                        + (f" ({left} not added: already saved or the {max_facts} fact limit)" if left else ""))
        flash("Saved from your website: " + "; ".join(done) + ". Read each one before you use it; facts reach outreach "
              "only after you approve them.")
        return redirect(url_for("work_outreach_profile"), 303)

    # ------------------------------------------------------------------------------------------------ supporting facts
    @app.get("/work/outreach/profile/facts", endpoint="work_outreach_profile_facts")
    def work_outreach_profile_facts() -> Any:
        owner = guard()
        ensure_csrf()
        values = common(owner)
        values.update(max_facts=max_facts, form=None, errors=[])
        return framed("work_outreach_profile_facts.html", **values)

    def fact_text(form: Any) -> str:
        return " ".join(str(form.get("text") or "").split())[:240]

    @app.post("/work/outreach/profile/facts/add", endpoint="work_outreach_profile_fact_add")
    def work_outreach_profile_fact_add() -> Any:
        """A business fact typed here is saved Not approved: it is used in outreach only after Approve."""
        owner = post_guard()
        text = fact_text(request.form)
        if not text:
            flash("Write the fact first. Nothing was saved.")
            return redirect(url_for("work_outreach_profile_facts"), 303)
        if store().sender(owner) is None:   # facts live with the sender details; an empty record holds them until then
            store().save_sender(owner, business_name="", sender_name="", postal_address="", reply_to="", facts=[], alternatives={})
        outcome: dict[str, str] = {}

        def add(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if any(f.get("text") == text for f in facts):
                outcome["r"] = "exists"
                return facts
            if len(facts) >= max_facts:
                outcome["r"] = "full"
                return facts
            used = {int(f["id"][1:]) for f in facts if str(f.get("id", "")).startswith("S") and f["id"][1:].isdigit()}
            outcome["r"] = "added"
            return [*facts, {"id": f"S{max(used, default=0) + 1}", "text": text, "approved": False}]
        store().edit_sender_facts(owner, add)
        flash({"exists": "That fact is already saved, so nothing was added.",
               "full": f"You already have {max_facts} facts. Remove one on your sender details first. Nothing was saved.",
               "added": "Saved as Not approved. Read it once more and press Approve to let outreach use it."}[outcome.get("r", "exists")])
        return redirect(url_for("work_outreach_profile_facts"), 303)

    @app.post("/work/outreach/profile/facts/approve", endpoint="work_outreach_profile_fact_approve")
    def work_outreach_profile_fact_approve() -> Any:
        owner = post_guard()
        fid, shown = str(request.form.get("fact_id") or ""), str(request.form.get("text") or "")
        approve = request.form.get("action") != "unapprove"
        outcome: dict[str, str] = {}

        def change(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out = []
            for f in facts:
                if f.get("id") == fid:
                    if f.get("text") != shown:   # approve only the words the page showed
                        outcome["r"] = "changed"
                    else:
                        f = {**f, "approved": approve}
                        f.pop("suggested", None)
                        outcome["r"] = "done"
                out.append(f)
            return out
        store().edit_sender_facts(owner, change)
        flash({"changed": "That fact changed since this page was opened, so it was not approved. Read it again.",
               "done": "Approved: outreach may use these exact words." if approve else
               "No longer approved: outreach will not use it."}.get(outcome.get("r", ""), "That fact was not found."))
        return redirect(url_for("work_outreach_profile_facts"), 303)

    @app.post("/work/outreach/profile/facts/edit", endpoint="work_outreach_profile_fact_edit")
    def work_outreach_profile_fact_edit() -> Any:
        """New wording is never approved: the edited fact waits for Approve again. Résumé excerpts are not edited
        here (they must stay exactly as written in the résumé)."""
        owner = post_guard()
        fid, text = str(request.form.get("fact_id") or ""), fact_text(request.form)
        outcome: dict[str, str] = {}

        def change(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out = []
            for f in facts:
                if f.get("id") == fid:
                    if f.get("source") == "resume":
                        outcome["r"] = "resume"
                    elif text and text != f.get("text"):
                        f = {k: v for k, v in f.items() if k not in ("source", "excerpt_id", "suggested")}
                        f.update(text=text, approved=False)
                        outcome["r"] = "edited"
                    else:
                        outcome["r"] = "same"
                out.append(f)
            return out
        store().edit_sender_facts(owner, change)
        flash({"resume": "Résumé excerpts stay exactly as written. Remove it on the résumé page and approve another "
                         "excerpt instead.",
               "edited": "Saved the new wording as Not approved. Approve it when it reads right.",
               "same": "Nothing changed."}.get(outcome.get("r", ""), "That fact was not found."))
        return redirect(url_for("work_outreach_profile_facts"), 303)

    # ------------------------------------------------------------------------------------------------ searching
    def find_view(owner: str, *, ids: list[str] | None = None, overrides: dict[str, Any] | None = None,
                  errors: list[str] | None = None, status: int = 200) -> Any:
        values = common(owner)
        chosen = bp.selected(values["services"], ids or [])
        configs = bp.configs_for(values["profile"], chosen, overrides or None)
        values.update(chosen_ids=[s["id"] for s in chosen] if ids else [], configs=configs, overrides=overrides or {},
                      errors=errors or [], posted_ready=bool(values["facts"] and any(f["approved"] for f in values["facts"])),
                      blocked=prospect_blockers(values["profile"], configs), sizes=bp.BUYER_SIZES,
                      coverage=coverage_notes(values["profile"], chosen))
        return framed("work_outreach_profile_find.html", **values), status

    def places_of(areas: list[str]) -> tuple[str, ...]:
        """A service's areas as the Leads search reads them ("Fresno, CA", "93721"). Raises ValueError."""
        from gambit.outreach.buyers import RunInputs
        got = RunInputs.parse({"service": "x", "where": ", ".join(areas), "buyer_kind": "other", "extra_words": "x",
                               "next_step": "x", "count": "1"})
        return (*got.cities, *got.zips)

    def custom_searches(config: dict[str, Any]) -> list[Any]:
        return [rec.custom_search(x) for x in config.get("custom_categories") or []]

    def search_plan(configs: list[dict[str, Any]]) -> tuple[tuple[Any, ...], list[str]]:
        """2026-12-19 (refinement): what one search looks for around each place: each service's own searchable
        categories and own customer types, in that service's own areas only. Sets ``places`` and ``custom_search`` on
        each config (saved with the search, for the explanations). Returns (plan, problems)."""
        from gambit.outreach.buyers import ANYWHERE, MAX_PLACES, NATIONWIDE
        problems: list[str] = []
        order: list[str] = []
        per: dict[str, tuple[list[str], list[str]]] = {}
        wide = False
        for c in configs:
            keys = [k for k in c.get("categories") or [] if rec.osm_filters([k])]
            own = custom_searches(c)
            terms = [s.terms[0] for s in own if s.searchable]
            c["custom_search"] = {s.name: (s.terms[0] if s.terms else "") for s in own}
            if not keys and not terms:
                c["places"] = []
                continue
            try:
                places = places_of(c["areas"]) if c.get("areas") else ()
            except ValueError as error:
                problems.append(f"{c['service']}: {error}")
                continue
            c["places"] = list(places)
            if not places:
                problems.append(f"{c['service']} has no service area. Add cities or ZIP codes to it, or search the "
                                "other services without it.")
                continue
            wide = wide or places[0] in (ANYWHERE, NATIONWIDE)
            for place in places:
                if place not in per:
                    order.append(place)
                    per[place] = ([], [])
                per[place][0].extend(k for k in keys if k not in per[place][0])
                per[place][1].extend(x for x in terms if x not in per[place][1])
        if wide and len(order) > 1:
            problems.append("One chosen service works anywhere and another in set places. Search them one at a time.")
        if len(order) > MAX_PLACES:
            problems.append(f"Together these services cover {len(order)} places, and one search covers up to "
                            f"{MAX_PLACES}. Search fewer services at once.")
        return tuple((place, tuple(per[place][0]), tuple(per[place][1])) for place in order), problems

    def prospect_blockers(profile: dict[str, Any] | None, configs: list[dict[str, Any]]) -> list[str]:
        """Why a search for businesses cannot run with these settings, said plainly (never a silent empty result)."""
        out = []
        if not configs:
            return ["Add or restore a service first."]
        if (profile or {}).get("customers", {}).get("opportunities") == "posted":
            out.append("Your profile says proposal requests only. Change it under Ideal customers to search for businesses.")
        own = [s for c in configs for s in custom_searches(c)]
        if not any(k in rec.categories() and rec.categories()[k].searchable for c in configs for k in c["categories"]) and not any(s.searchable for s in own):
            line = ("None of the chosen customer types can be searched in Solwise's business list yet. Choose a "
                    "searchable customer type (marked Searchable) or search proposal requests.")
            for s in own[:3]:
                alt = ", ".join(rec.category_label(k) for k in s.alternatives)
                line += f' "{s.name}" cannot be searched: {s.reason}.' + (f" Try {alt}." if alt else "")
            out.append(line)
        if not any(c["areas"] for c in configs):
            out.append("Say where to look: add cities or ZIP codes to your profile, or use them for this search.")
        if any(c["size_rule"] == "required_known" for c in configs):
            out.append("You require a known business size, and Solwise's business list does not publish employee counts, "
                       "so this search would find no one. Under Change for this search, choose Preferred to search "
                       "with every business's size shown as unknown, or search proposal requests.")
        return out

    def starts(owner: str) -> list[dict[str, Any]]:
        """2026-12-22 (product experience): each active service as a search Find buyers can start in one press: who it looks
        for, where, and whether it can run yet. The same checks as the search page; reads saved settings only."""
        profile = profile_store().profile(owner)
        out = []
        for c in bp.configs_for(profile, bp.selected(profile_store().services(owner), [])):
            customers = [rec.category_label(k) for k in c["categories"]] + list(c.get("custom_categories") or [])
            out.append({"id": c["service_id"], "name": c["service"], "customers": customers, "areas": list(c["areas"]),
                        "ready": not prospect_blockers(profile, [c]) and not search_plan([c])[1]})
        return out
    app.extensions["profile_starts"] = starts

    @app.get("/work/outreach/profile/find", endpoint="work_outreach_profile_find")
    def work_outreach_profile_find() -> Any:
        owner = guard()
        ensure_csrf()
        return find_view(owner, ids=request.args.getlist("services"))

    @app.post("/work/outreach/profile/find/preview", endpoint="work_outreach_profile_find_preview")
    def work_outreach_profile_find_preview() -> Any:
        """The search page again with the chosen services and "Use for this search" settings applied: a POST, so the
        form's security token never lands in the address bar, history or logs. Saves nothing and searches nothing."""
        owner = post_guard()
        return find_view(owner, ids=request.form.getlist("services"), overrides=overrides_from(request.form))

    @app.post("/work/outreach/profile/find/prospects", endpoint="work_outreach_profile_find_prospects")
    def work_outreach_profile_find_prospects() -> Any:
        """Search Solwise's business list for the chosen services' customer types, in the service area."""
        from dataclasses import replace

        from gambit.outreach.buyers import PROFILE_KIND, RunInputs
        from gambit.outreach.profile import DEFAULT_NEXT_STEP
        owner = post_guard()
        f = request.form
        ids, overrides = f.getlist("services"), overrides_from(f)
        if not ids:
            return find_view(owner, errors=["Choose at least one service to search for."], status=400)
        profile = profile_store().profile(owner)
        services = bp.selected(profile_store().services(owner), ids)
        configs = bp.configs_for(profile, services, overrides)
        problems = prospect_blockers(profile, configs)
        if not services or problems:
            return find_view(owner, ids=ids, overrides=overrides, errors=problems or ["Those services are archived."], status=400)
        plan, plan_problems = search_plan(configs)
        if plan_problems or not plan:
            return find_view(owner, ids=ids, overrides=overrides, status=400,
                             errors=plan_problems or ["None of the chosen services has a searchable customer type."])
        cats = tuple(dict.fromkeys(k for _, keys, _ in plan for k in keys))
        terms = tuple(dict.fromkeys(x for _, _, names in plan for x in names))
        count = str(f.get("count") or "10")
        try:
            base = RunInputs.parse({"service": "; ".join(c["service"] for c in configs)[:200],
                                    "where": ", ".join(place for place, _, _ in plan), "buyer_kind": "other",
                                    "extra_words": ", ".join([*(rec.category_label(k) for k in cats), *terms])[:200],
                                    "next_step": DEFAULT_NEXT_STEP, "count": count if count.isdigit() else "10"})
        except ValueError as error:
            return find_view(owner, ids=ids, overrides=overrides, errors=[str(error)], status=400)
        known = set(base.cities) | set(base.zips)
        inputs = replace(base, buyer_kind=PROFILE_KIND, categories=cats,
                         # 2026-12-19: excluded words also leave out businesses whose names include them
                         exclude_orgs=tuple(dict.fromkeys(x for c in configs for x in (*c["exclude_orgs"],
                                                                                       *(c.get("exclude_words") or [])))),
                         plan=tuple(row for row in plan if row[0] in known))
        snap = bp.snapshot(configs, profile_store().revision(owner))
        run_id = launch_run(owner, inputs, before_start=lambda rid: profile_store().record_search(owner, "prospects", snap, run_id=rid))
        if run_id is None:
            return redirect(url_for("work_outreach_profile_find"), 303)
        return redirect(url_for("work_outreach_run", run_id=run_id), 303)

    @app.post("/work/outreach/profile/find/save", endpoint="work_outreach_profile_save_search")
    def work_outreach_profile_save_search() -> Any:
        """"Save to my profile": the search page's area and size choices become the business defaults."""
        owner = post_guard()
        f = request.form
        form: dict[str, Any] = {}
        if f.get("override_areas"):
            form["areas"] = f.get("search_areas")
        if f.get("override_sizes"):
            form.update(sizes_sent="1", sizes=f.getlist("search_sizes"), size_rule=f.get("search_size_rule"))
        if not form:
            flash("Turn on a setting under Change for this search first. Nothing was saved.")
            return redirect(url_for("work_outreach_profile_find"), 303)
        try:
            profile_store().save_profile(owner, bp.clean_profile(_Form(form), profile_store().profile(owner)),
                                         expected=revision_of(f))
        except bp.StaleProfile:
            flash(STALE)
            return redirect(url_for("work_outreach_profile_find"), 303)
        except bp.ProfileError as error:
            flash(str(error))
            return redirect(url_for("work_outreach_profile_find"), 303)
        flash("Saved to your profile as the business default.")
        return redirect(url_for("work_outreach_profile_find", services=f.getlist("services")), 303)

    @app.get("/work/outreach/profile/results/<int:run_id>", endpoint="work_outreach_profile_results")
    def work_outreach_profile_results(run_id: int) -> Any:
        """Why each business from a profile search was shown, from the settings that search saved."""
        owner = guard()
        ensure_csrf()
        run = store().run(owner, run_id)
        search = profile_store().search_for_run(owner, run_id)
        if run is None or search is None:
            flash("That search was not started from your business profile, or it was deleted.")
            return redirect(url_for("work_outreach_profile"), 303)
        configs = search["config"].get("services") or []
        rows = [{"p": p, **bp.prospect_context(search, p)} for p in store().prospects(owner, run_id)]
        values = common(owner)
        values.update(run=run, search=search, rows=rows, configs=configs,
                      changed=values["revision"] != search["revision"])
        values["trail_extra"] = {"work_outreach_run": ("Buyers for " + ", ".join(c.get("service") or "" for c in configs),
                                                       url_for("work_outreach_run", run_id=run_id))}
        return framed("work_outreach_profile_results.html", **values)


class _Form(dict):
    """A plain dict with ``getlist``, for re-using the profile cleaner."""

    def getlist(self, name: str) -> list[str]:
        v = self.get(name)
        return list(v) if isinstance(v, (list, tuple)) else ([] if v is None else [v])
