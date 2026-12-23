"""Leads call list pages (2026-12-13). Every route is the signed-in owner's own workspace; Do not call is enforced in
``OutreachStore.call_add`` for single and bulk additions alike, never only in the page."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import abort, redirect, request, url_for

from gambit.outreach import calls, cards, pipeline
from gambit.outreach.details import format_phone
from gambit.outreach.store import OutreachStore

MAX_BULK = 200


def _added_message(out: dict[str, int]) -> str:
    parts = [f"{out['added']} added to your call list"]
    if out["already"]:
        parts.append(f"{out['already']} already on it")
    if out["do_not_call"]:
        parts.append(f"{out['do_not_call']} not added: the number is on your Do not call list")
    if out["no_phone"]:
        parts.append(f"{out['no_phone']} not added: no phone number")
    return "; ".join(parts) + "."


def register_call_routes(app: Any, *, guard: Callable[[], str], post_guard: Callable[[], str],
                         store: Callable[[], OutreachStore], framed: Callable[..., Any], flash: Callable[[str], None],
                         pop_notice: Callable[[], str | None]) -> None:
    def back(default: str) -> Any:
        run_id, lead = request.form.get("run_id", ""), request.form.get("prospect_id", "")
        if request.form.get("back") == "lead" and lead.isdigit():   # 2026-12-22: pressed on the lead's own page
            return redirect(url_for("work_outreach_lead", prospect_id=int(lead)))
        return redirect(url_for("work_outreach_run", run_id=int(run_id)) if run_id.isdigit() and request.form.get("from") == "run"
                        else default)

    @app.get("/work/outreach/calls", endpoint="work_outreach_calls")
    def work_outreach_calls() -> Any:
        owner = guard()
        entries = store().call_list(owner, store()._clock())
        leads = {p["call"]["id"]: p for p in store().leads(owner) if p["call"]} if entries else {}
        entries = [e for e in entries if e["id"] not in leads   # 2026-12-22: a closed lead is not called; reopening brings it back
                   or pipeline.stage_of(leads[e["id"]], leads[e["id"]]["draft"]) not in pipeline.CLOSED]
        for e in entries:
            e["phone_shown"] = format_phone(e["phone"])
            e["callback_shown"] = calls.shown(e["callback_at"])
            e["callback_value"] = calls.form_value(e["callback_at"])
            lead = leads.get(e["id"])   # 2026-12-22: why you are calling, on the page you call from; none once it is deleted
            e["lead"], e["why"] = lead, cards.reason(lead).get("fit", "") if lead else ""
            e["opener"] = ((lead or {}).get("draft") or {}).get("call_opener") or ""
            for h in e["history"]:
                h["label"] = calls.HISTORY_LABELS.get(h["outcome"], h["outcome"])
                h["at_shown"] = calls.shown(h["at"])
                h["callback_shown"] = calls.shown(h["callback_at"])
        return framed("work_outreach_calls.html", page="work", entries=entries, outcomes=calls.CALL_OUTCOMES,
                      zone=calls.ZONE_LABEL, notice=pop_notice(), has_leads=bool(entries or store().runs(owner)), due=sum(1 for e in entries if e["due"]))

    @app.post("/work/outreach/calls/add", endpoint="work_outreach_calls_add")
    def work_outreach_calls_add() -> Any:
        """The leads picked (one or more ``prospect_id``), or a whole search's leads to call (``run_id`` with ``all``).
        With a ``run_id``, only that search's leads are taken. The store refuses numbers on the Do not call list either
        way. 2026-12-13 (review): bulk add honors the leads picked, not only "all"."""
        owner = post_guard()
        picked = list(dict.fromkeys(int(v) for v in request.form.getlist("prospect_id") if str(v).isdigit()))
        run_id = str(request.form.get("run_id") or "")
        ids: list[int] = []
        if run_id.isdigit():
            if store().run(owner, int(run_id)) is None:
                abort(404)
            in_run = store().prospects(owner, int(run_id))
            if request.form.get("all") == "1":
                ids = [p["id"] for p in in_run
                       if not p.get("contact_email") and (p.get("details") or {}).get("lead")
                       and (p.get("details") or {}).get("phones")]
            else:
                ours = {p["id"] for p in in_run}
                ids = [i for i in picked if i in ours]
        else:
            ids = picked
        ids = ids[:MAX_BULK]
        if not ids:
            flash("No leads to call were picked. Tick Pick for the call list on the leads you want.")
        else:
            flash(_added_message(store().call_add(owner, ids)))
        return back(url_for("work_outreach_calls"))

    def entry_or_404(owner: str, queue_id: int) -> dict[str, Any]:
        entry = store().call_entry(owner, queue_id)
        if entry is None:
            abort(404)
        return entry

    @app.post("/work/outreach/calls/<int:queue_id>/log", endpoint="work_outreach_calls_log")
    def work_outreach_calls_log(queue_id: int) -> Any:
        owner = post_guard()
        entry = entry_or_404(owner, queue_id)
        here = (url_for("work_outreach_lead", prospect_id=entry["prospect_id"]) if request.form.get("back") == "lead"
                else url_for("work_outreach_calls"))   # 2026-12-22: logged on the lead's own page
        outcome = str(request.form.get("outcome") or "")
        try:
            when = calls.callback_from_form(str(request.form.get("callback_at") or ""))
            if outcome not in calls.CALL_OUTCOMES:
                raise ValueError("Pick what happened on the call.")
        except ValueError as error:
            flash(str(error))
            return redirect(here)
        if store().call_log(owner, queue_id, outcome, str(request.form.get("note") or "").strip(),
                            "" if outcome in calls.FINISHED else when):
            flash(f"Call to {entry['organization']} logged: {calls.CALL_OUTCOMES[outcome]}."
                  + (" That number is now on your Do not call list." if outcome == "do_not_call" else ""))
        else:
            flash(f"{entry['organization']} is no longer on your call list.")
        return redirect(here)

    @app.post("/work/outreach/calls/<int:queue_id>/callback", endpoint="work_outreach_calls_callback")
    def work_outreach_calls_callback(queue_id: int) -> Any:
        """Move (``callback_at``) or clear (``clear``) a callback."""
        owner = post_guard()
        entry = entry_or_404(owner, queue_id)
        try:
            when = "" if request.form.get("clear") == "1" else calls.callback_from_form(str(request.form.get("callback_at") or ""))
            if not when and request.form.get("clear") != "1":
                raise ValueError("Pick a date and time for the callback.")
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("work_outreach_calls"))
        if store().call_set_callback(owner, queue_id, when):
            flash(f"Callback for {entry['organization']} " + (f"moved to {calls.shown(when)} ({calls.ZONE_LABEL})." if when
                                                               else "cleared."))
        return redirect(url_for("work_outreach_calls"))

    @app.post("/work/outreach/calls/do-not-call", endpoint="work_outreach_calls_dnc")
    def work_outreach_calls_dnc() -> Any:
        """Mark a number Do not call: from a listed entry (``queue_id``) or typed in."""
        owner = post_guard()
        qid = str(request.form.get("queue_id") or "")
        phone = entry_or_404(owner, int(qid))["phone"] if qid.isdigit() else str(request.form.get("phone") or "")
        if store().do_not_call(owner, phone, "marked by you"):
            flash(f"{format_phone(phone) if phone.isdigit() else phone} is on your Do not call list. It will not be added "
                  "to your call list again, from any lead or search.")
        else:
            flash("That is not a US phone number.")
        return back(url_for("work_outreach_calls"))
