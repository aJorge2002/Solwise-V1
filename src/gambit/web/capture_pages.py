"""Members' capture pages in the Agency area (2026-11-23, project 4): booking setup (people, hours, Google connect links,
booking types, the public link), appointments, forms (builder, embed code, submissions) and website chat settings.
Same rules as the other Agency pages: private, no-store, POSTs need the same origin and CSRF, 404 for anything outside
the member's agency or visible clients. Setup is owner and admin only; staff see and update appointments."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from flask import abort, redirect, request, session, url_for

from gambit.capture import availability, chat, forms
from gambit.capture.booking import STATUS_LABELS, _naive as _naive_utc
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.web.agency_routes import AgencyPages
from gambit.web.brand_pages import link_base

ENDPOINTS = ("agency_booking", "agency_appointments", "agency_appointment", "agency_forms", "agency_chat",
             "agency_book")
DAY_NAMES = (("mon", "Monday"), ("tue", "Tuesday"), ("wed", "Wednesday"), ("thu", "Thursday"), ("fri", "Friday"),
             ("sat", "Saturday"), ("sun", "Sunday"))
FIELD_CHOICES = (("name", "Name"), ("phone", "Phone"), ("email", "Email"), ("message", "Message"))


def hours_from_form(f: Any) -> dict[str, list[list[str]]]:
    out = {}
    for day, _label in DAY_NAMES:
        start, end = f.get(f"{day}_start", "").strip(), f.get(f"{day}_end", "").strip()
        if f.get(f"{day}_on") and start and end:
            out[day] = [[start, end]]
    return out


def register_capture_pages(app: Any, *, pages: AgencyPages, capture: Callable[[], Any]) -> None:
    def cap() -> Any:
        found = capture()
        if found is None:
            abort(404)
        return found

    @app.context_processor
    def capture_nav() -> dict[str, Any]:
        return {"capture_on": capture() is not None}

    def require_setup(c: Any, actor: Actor, agency_id: int, client_id: int) -> None:
        def go(conn: Any, p: Any) -> None:
            if p.is_agent or "capture.setup" not in p.allowed:
                raise Forbidden("capture.setup")
        c.crm._read(actor, agency_id, go, client_id=client_id)

    def c_url(path: str, agency_id: int | None = None) -> str:
        return link_base(agency_id) + path   # 2026-11-24 (white label): the agency's domain when connected

    # ------------------------------------------------------------------ booking setup
    @app.route("/agency/c/<int:client_id>/booking", methods=["GET", "POST"], endpoint="agency_booking")
    @pages.guarded
    def agency_booking(client_id: int) -> Any:
        c = cap()
        actor, agency_id, _row, _rows = pages.context()
        require_setup(c, actor, agency_id, client_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            person = f.get("person_id", 0, type=int)
            kind = f.get("type_id", 0, type=int)
            numbers = {k: f.get(k, type=int) for k in ("minutes", "notice_minutes", "buffer_minutes", "days_ahead")
                       if f.get(k, "").strip()}
            if op == "slug":
                c.crm.set_client_slug(actor, agency_id, client_id, f.get("slug", ""))
                pages.notice("Link name saved.")
            elif op == "person_add":
                c.add_person(actor, agency_id, client_id, name=f.get("name", ""), email=f.get("email", ""),
                             hours=hours_from_form(f) or None)
                pages.notice("Person added. Send them their link to connect a calendar.")
            elif op == "person_update":
                c.update_person(actor, agency_id, client_id, person, name=f.get("name", ""), email=f.get("email", ""),
                                hours=hours_from_form(f), active=f.get("active") == "1")
                pages.notice("Saved.")
            elif op == "person_disconnect":
                c.disconnect_google(actor, agency_id, client_id, person)
                pages.notice("Calendar disconnected. Their old link no longer works.")
            elif op == "type_add":
                c.add_type(actor, agency_id, client_id, name=f.get("name", ""), description=f.get("description", ""),
                           confirm_first=f.get("confirm_first") == "1",
                           people=[int(x) for x in f.getlist("people") if x.isdigit()], **numbers)
                pages.notice("Booking type added.")
            elif op == "type_update":
                c.update_type(actor, agency_id, client_id, kind, name=f.get("name", ""),
                              description=f.get("description", ""), confirm_first=f.get("confirm_first") == "1",
                              active=f.get("active") == "1", people=[int(x) for x in f.getlist("people") if x.isdigit()],
                              **numbers)
                pages.notice("Saved.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_booking", client_id=client_id))
        client = c.crm.get_client(actor, agency_id, client_id)
        people = c.people(actor, agency_id, client_id)
        for p in people:
            p["link"] = c_url(url_for("cap_connect", token=c.person_token(actor, agency_id, client_id, p["id"])))
        return pages.client_page("booking.html", client_id, people=people, kinds=c.types(actor, agency_id, client_id),
                                 day_names=DAY_NAMES, booking_link=c_url(url_for("cap_booking", slug=client["slug"]), agency_id),
                                 google_ready=c.google is not None)

    # ------------------------------------------------------------------ appointments
    @app.get("/agency/c/<int:client_id>/appointments", endpoint="agency_appointments")
    @pages.guarded
    def agency_appointments(client_id: int) -> Any:
        c = cap()
        actor, agency_id, _row, _rows = pages.context()
        show = request.args.get("show") if request.args.get("show") in ("upcoming", "past") else "upcoming"
        rows = c.appointments(actor, agency_id, client_id, show=show)
        # UI revamp 3b (spec 8.7): upcoming grouped by the client's local day, and the Book a time card
        zone = pages_client_zone(c, actor, agency_id, client_id)
        today = availability.to_local(c.now(), zone).date()
        groups: dict[str, list[Any]] = {"Today": [], "Tomorrow": [], "Later": []}
        for a in rows:
            day = availability.to_local(_naive_utc(a["start_utc"]), zone).date()
            groups["Today" if day <= today else "Tomorrow" if day == today + timedelta(days=1) else "Later"].append(a)
        kind, times = book_card(c, actor, agency_id, client_id, today, zone)
        return pages.client_page("appointments.html", client_id, rows=rows, show=show, status_labels_appt=STATUS_LABELS,
                                 groups=groups, book_kind=kind, book_times=times)

    def _day_label(moment: Any, label: str) -> str:
        """3b review M12: \"Tue Dec 1, 10:45 am\"; the card spans 14 days, so the weekday alone can mean two days."""
        return f"{moment:%a %b} {moment.day}, {label}"

    def pages_client_zone(c: Any, actor: Any, agency_id: int, client_id: int) -> str:
        return c.crm.get_client(actor, agency_id, client_id)["timezone"] or "America/Los_Angeles"

    def book_card(c: Any, actor: Any, agency_id: int, client_id: int, today: Any, zone: str) -> tuple[Any, list[Any]]:
        """The first active booking type and its next 6 free times ("Tue Dec 1, 10:45 am"), or (None, [])."""
        kinds = [k for k in c.types(actor, agency_id, client_id) if k.get("active", 1)]
        if not kinds:
            return None, []
        try:
            offered = c.member_free_times(actor, agency_id, client_id, kinds[0]["id"], today, 14)
        except (Forbidden, NotFound):
            return None, []
        times = [{"start": t["start"], "label": _day_label(availability.to_local(_naive_utc(t['start']), zone), t['label'])}
                 for day in sorted(offered) for t in offered[day]][:6]
        return kinds[0], times

    @app.route("/agency/c/<int:client_id>/book", methods=["GET", "POST"], endpoint="agency_book")   # UI revamp 3b
    @pages.guarded
    def agency_book(client_id: int) -> Any:
        c = cap()
        actor, agency_id, _row, _rows = pages.context()
        if c.crm.get_client(actor, agency_id, client_id).get("archived_at"):   # review minors M-c: no times to fill in
            pages.notice("This client is archived. Restore it to make changes.")
            return redirect(url_for("agency_appointments", client_id=client_id))
        zone = pages_client_zone(c, actor, agency_id, client_id)
        kinds = [k for k in c.types(actor, agency_id, client_id) if k.get("active", 1)]
        source = request.form if request.method == "POST" else request.args
        wanted = source.get("type", type=int)
        kind = next((k for k in kinds if k["id"] == wanted), None) if wanted is not None else (kinds[0] if kinds else None)
        if kind is None:
            abort(404)
        typed = {"name": "", "phone": "", "email": "", "note": ""}
        problem = None
        if request.method == "POST":
            typed = {k: (request.form.get(k) or "")[:2000] for k in typed}
            try:
                got = c.book_for(actor, agency_id, client_id, kind["id"], request.form.get("start", ""), **typed)
            except Invalid as refused:   # spec 10: shown on the page with what was typed, not a redirect
                problem = str(refused)
            else:
                moment = availability.to_local(_naive_utc(got["start"]), zone)
                when = f"{moment:%a %b} {moment.day} at {availability.local_label(_naive_utc(got['start']), zone)}"
                name = typed["name"].strip()
                pages.notice(f"Booked {name} for {when}." if got.get("again") else   # 3b review I2: a double click
                             f"Booked {name} for {when}. " + ("We sent her the details." if got["told"] else
                                                               "We could not send her the details, so tell her yourself."))
                return redirect(url_for("agency_appointments", client_id=client_id))
        elif request.args.get("contact", type=int):
            try:
                person = c.crm.get_contact(actor, agency_id, client_id, request.args.get("contact", type=int))
                typed.update(name=f"{person['first_name']} {person['last_name']}".strip(), phone=person["phone"] or "",
                             email=person["email"] or "")
            except NotFound:
                pass
        today = availability.to_local(c.now(), zone).date()
        try:
            day = date.fromisoformat(source.get("date", "")) if source.get("date") else today
        except ValueError:
            day = today
        day = max(day, today)
        if day > today + timedelta(days=365):   # 3b review M5: a far date is today, not an overflow
            day = today
        offered = c.member_free_times(actor, agency_id, client_id, kind["id"], day, 1)
        page = pages.client_page("book.html", client_id, kinds=kinds, kind=kind, day=day,
                                 days=[today + timedelta(days=i) for i in range(7)], times=offered.get(day.isoformat(), []),
                                 typed=typed, problem=problem)
        return page

    @app.route("/agency/c/<int:client_id>/appointments/<int:appointment_id>", methods=["GET", "POST"],
               endpoint="agency_appointment")
    @pages.guarded
    def agency_appointment(client_id: int, appointment_id: int) -> Any:
        c = cap()
        actor, agency_id, _row, _rows = pages.context()
        if request.method == "POST":
            c.set_status(actor, agency_id, client_id, appointment_id, request.form.get("status", ""))
            pages.notice("Saved.")
            return redirect(url_for("agency_appointment", client_id=client_id, appointment_id=appointment_id))
        return pages.client_page("appointment.html", client_id, appt=c.get_appointment(actor, agency_id, client_id,
                                                                                         appointment_id),
                                 status_labels_appt=STATUS_LABELS)

    # ------------------------------------------------------------------ forms
    @app.route("/agency/c/<int:client_id>/forms", methods=["GET", "POST"], endpoint="agency_forms")
    @pages.guarded
    def agency_forms(client_id: int) -> Any:
        c = cap()
        actor, agency_id, _row, _rows = pages.context()
        require_setup(c, actor, agency_id, client_id)
        custom = c.crm.list_fields(actor, agency_id, client_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            fields = [{"key": key, "label": f.get(f"label_{key}", "") or label, "required": f.get(f"field_{key}") == "required"}
                      for key, label in FIELD_CHOICES if f.get(f"field_{key}") in ("required", "optional")]
            fields += [{"key": f"field:{x['id']}", "label": x["label"],
                        "required": f.get(f"field_field:{x['id']}") == "required"}
                       for x in custom if f.get(f"field_field:{x['id']}") in ("required", "optional")]
            if op == "form_add":
                forms.add_form(c, actor, agency_id, client_id, name=f.get("name", ""), fields=fields,
                               sms_text=f.get("sms_text", ""), thank_you=f.get("thank_you", ""))
                pages.notice("Form made. Copy its link or embed code below.")
            elif op == "form_update":
                forms.update_form(c, actor, agency_id, client_id, f.get("form_id", 0, type=int), name=f.get("name", ""),
                                  fields=fields, sms_text=f.get("sms_text", ""), thank_you=f.get("thank_you", ""),
                                  active=f.get("active") == "1")
                pages.notice("Saved.")
            else:
                raise Invalid("Pick a step on the page.")
            return redirect(url_for("agency_forms", client_id=client_id))
        client = c.crm.get_client(actor, agency_id, client_id)
        all_forms = forms.list_forms(c, actor, agency_id, client_id)
        for x in all_forms:
            x["link"] = c_url(url_for("cap_form", slug=client["slug"], form_slug=x["slug"]), agency_id)
            x["keys"] = {f["key"]: ("required" if f["required"] else "optional") for f in x["fields"]}
        chosen = request.args.get("form", type=int)
        subs = forms.submissions(c, actor, agency_id, client_id, chosen) if chosen else []
        return pages.client_page("forms.html", client_id, forms_list=all_forms, custom=custom, choices=FIELD_CHOICES,
                                 chosen=chosen, subs=subs)

    # ------------------------------------------------------------------ chat
    @app.route("/agency/c/<int:client_id>/chat", methods=["GET", "POST"], endpoint="agency_chat")
    @pages.guarded
    def agency_chat(client_id: int) -> Any:
        c = cap()
        actor, agency_id, _row, _rows = pages.context()
        require_setup(c, actor, agency_id, client_id)
        if request.method == "POST":
            chat.set_chat(c, actor, agency_id, client_id, on=request.form.get("on") == "1",
                          greeting=request.form.get("greeting", ""))
            pages.notice("Saved.")
            return redirect(url_for("agency_chat", client_id=client_id))
        client = c.crm.get_client(actor, agency_id, client_id)
        return pages.client_page("chat.html", client_id, settings=chat.settings(c, actor, agency_id, client_id),
                                 snippet=c_url(url_for("cap_chat_js", slug=client["slug"]), agency_id))

    # ------------------------------------------------------------------ the one Calendar page
    def calendar_extras(user: Any, tz: str, first: Any, last: Any, client_filter: int | None) -> dict[str, list[dict]]:
        """Appointments the member can see, placed on the member's own local days, for /work/calendar."""
        found = capture()
        out: dict[str, list[dict[str, Any]]] = {}
        if found is None or user is None:
            return out
        rows = pages.memberships(user)
        if not rows:
            return out
        chosen = session.get("agency_id")
        row = next((r for r in rows if r["agency_id"] == chosen), next((r for r in rows if r["role"] != "client"), rows[0]))   # final review I1: a staff agency before a client login
        start = availability.to_utc(datetime.combine(first, datetime.min.time()), tz) - timedelta(days=1)
        end = availability.to_utc(datetime.combine(last, datetime.max.time()), tz) + timedelta(days=1)
        from gambit.workspace import dates
        for item in found.calendar_items(Actor.user(user.id), row["agency_id"], start, end, client_id=client_filter):
            begin = availability.to_local(datetime.fromisoformat(item["start_utc"]), tz)
            finish = availability.to_local(datetime.fromisoformat(item["end_utc"]), tz)
            if first <= begin.date() <= last:
                out.setdefault(begin.date().isoformat(), []).append(item | {
                    "appointment": True, "all_day": False, "kind": "appointment",
                    "shown": dates.Shown(begin.date(), begin.strftime("%H:%M"), finish.strftime("%H:%M"), False, ""),
                    "link": url_for("agency_appointment", client_id=item["client_id"], appointment_id=item["id"])})
        return out
    app.config["CALENDAR_EXTRAS"] = calendar_extras

    def calendar_clients(user: Any) -> list[dict[str, Any]]:
        """The clients a member can filter the Calendar by (only when capture is on and they belong to an agency)."""
        found = capture()
        rows = pages.memberships(user) if (found is not None and user is not None) else []
        if not rows:
            return []
        chosen = session.get("agency_id")
        row = next((r for r in rows if r["agency_id"] == chosen), next((r for r in rows if r["role"] != "client"), rows[0]))   # final review I1: a staff agency before a client login
        try:
            return [{"id": c["id"], "name": c["name"]} for c in found.crm.visible_clients(Actor.user(user.id), row["agency_id"])]
        except Exception:   # noqa: BLE001 - the filter is optional
            return []
    app.config["CALENDAR_CLIENTS"] = calendar_clients
