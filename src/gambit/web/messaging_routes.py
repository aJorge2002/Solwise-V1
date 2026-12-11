"""Messaging pages in the Agency area (2026-11-22, project 2): the per-client setup checklist (owner and admin), the
inbox and replies, the call log and recordings, usage and cost, and the health page. Spec:
docs/superpowers/specs/2026-11-22-messaging-design.md.

Same rules as the Agency pages: private, no-store, POSTs need the same origin and CSRF, another agency's or a hidden
client's record answers 404. With messaging off (GAMBIT_MESSAGING_MODE unset) every page here answers 404. Recordings
and pictures are fetched from Twilio for signed-in members only and are never stored. Logs name ids, never contacts."""

from __future__ import annotations

import json
from collections import OrderedDict
import logging
from collections.abc import Callable
from datetime import UTC, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import abort, g, make_response, redirect, request, session, url_for

from gambit.crm import today
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound
from gambit.integrations.http import ProviderError
from gambit.capture import chat
from gambit.messaging import ai_replies, learned_answers
from gambit.messaging import a2p, calls, email_domains, email_inbound, email_send, forwarding, numbers, porting, reports, sms
from gambit.messaging.rules import utc_naive
from gambit.web.agency_routes import AgencyPages


def ROLE_ACTIONS_FOR(row: dict) -> frozenset:   # noqa: N802 - the member's actions by role (review I1)
    from gambit.crm.access import ROLE_ACTIONS
    return ROLE_ACTIONS.get(row.get("role", ""), frozenset())

log = logging.getLogger(__name__)
ENDPOINTS = ("agency_messaging", "agency_inbox", "agency_conversation", "agency_message_media", "agency_calls",
             "agency_call_recording", "agency_client_usage", "agency_usage", "agency_health", "agency_unmatched_email",
             "agency_sol_replies", "agency_sol_suggestion", "agency_ai_agents", "agency_sol_learn",
             "agency_message_stop", "agency_agents_hub", "agency_agent_page",   # 2026-11-26: Agents as their own section
             "agency_outreach_start", "agency_outreach",   # 2026-12-11: Start outreach from one agent
             "agency_agent_new",   # 2026-12-11: one page to make an agent
             "agency_answer", "agency_conversation_assign")   # 2026-11-27: Stage 5 one inbox
A2P_FIELDS = ("kind", "legal_name", "ein", "business_type", "industry", "street", "city", "region", "postal_code",
              "website", "contact_name", "contact_email", "contact_phone", "rep_first_name", "rep_last_name", "rep_email",
              "rep_phone", "rep_title", "rep_position", "first_name", "last_name", "mobile", "email", "sample_1",
              "sample_2", "opt_in")
A2P_LABELS = today.TEXTING_WORDS   # one map for this page and the Set up page
SEND_LABELS = {"queued": "waiting to send", "sending": "sending", "sent": "sent", "delivered": "delivered",
               "undelivered": "not delivered", "failed": "not sent", "cancelled": "cancelled"}
PORT_LABELS = {"submitted": "Submitted", "waiting_for_signature": "Waiting for the signature",
               "in_progress": "In progress", "foc_set": "Date set", "completed": "Done", "rejected": "Turned down",
               "cancelled": "Cancelled", "not_found": "Not found"}
OUTCOME_LABELS = {"ringing": "Ringing", "answered": "Answered", "missed": "Missed", "voicemail": "Voicemail",
                  "retell": "Sent to the AI receptionist"}
PICTURE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
PROVIDER_TROUBLE = "Twilio or Amazon did not answer just now. Nothing was changed; try again in a minute."


def phone_text(number: str) -> str:
    """+15595550101 shown as (559) 555-0101; anything else as given."""
    digits = "".join(ch for ch in number or "" if ch.isdigit())
    if number and number.startswith("+1") and len(digits) == 11:
        return f"({digits[1:4]}) {digits[4:7]}-{digits[7:]}"
    return number or ""


def when_text(value: str, tz: str | None = None) -> str:
    """A stored UTC time shown in the client's time zone: "23 Nov 2026, 9:51 pm"."""
    try:
        moment = utc_naive(str(value)).replace(tzinfo=UTC).astimezone(ZoneInfo(tz or "America/Los_Angeles"))
    except (ValueError, ZoneInfoNotFoundError):
        return str(value or "")
    hour = moment.hour % 12 or 12
    return f"{moment.day} {moment:%b %Y}, {hour}:{moment:%M} {'am' if moment.hour < 12 else 'pm'}"


# A refused reply's words, kept on the server for the next page only (3a review I4; the session cookie is too small
# for an email). Same pattern as agency_routes._SEARCHES: in this process, newest 2,000.
_TYPED: "OrderedDict[tuple[str, int], dict[str, str]]" = OrderedDict()


def _remember_typed(key: tuple[str, int], typed: dict[str, str]) -> None:
    _TYPED.pop(key, None)
    _TYPED[key] = typed
    while len(_TYPED) > 2000:
        _TYPED.popitem(last=False)


def until_text(value: str, now: Any, tz: str | None = None) -> str:
    """When a waiting message will go (UI revamp 3a, spec 8.6): "8:00 am" within a day, else the full date and time."""
    try:
        moment = utc_naive(str(value))
    except ValueError:
        return str(value or "")
    if moment - now >= timedelta(hours=24):
        return when_text(value, tz)
    return when_text(value, tz).split(", ", 1)[-1]


def money_text(micro: int | None) -> str:
    return f"${(micro or 0) / 1_000_000:,.2f}"


def register_messaging_routes(app: Any, *, pages: AgencyPages, runtime: Callable[[], Any],
                              service: Callable[[], Any]) -> None:
    def pages_service_delete(actor: Actor, agency_id: int, client_id: int, confirm_name: str) -> None:
        service().delete_client(actor, agency_id, client_id, confirm_name)

    app.jinja_env.filters["phone"] = phone_text
    app.jinja_env.filters["money"] = money_text
    app.jinja_env.filters["when"] = when_text
    app.jinja_env.filters["until"] = until_text

    def rt() -> Any:
        found = runtime()
        if found is None:
            abort(404)
        return found

    @app.context_processor
    def messaging_nav() -> dict[str, Any]:
        found = runtime()
        # UI revamp 2.7: the ids too, for the picker's "New" beside each client (ints, as client ids are)
        values = {"messaging_on": found is not None, "messaging_unread": False, "messaging_unread_clients": frozenset()}
        user = g.get("user")
        if found is None or user is None:
            return values
        try:
            rows = pages.memberships(user)
            if rows:
                chosen = session.get("agency_id")
                row = next((r for r in rows if r["agency_id"] == chosen), next((r for r in rows if r["role"] != "client"), rows[0]))   # final review I1: a staff agency before a client login
                unread = frozenset(int(i) for i in found.msg.unread_clients(Actor.user(user.id), row["agency_id"]))
                values.update(messaging_unread=bool(unread), messaging_unread_clients=unread)
        except Exception:   # noqa: BLE001 - the sidebar must never break a page
            log.exception("Unread check failed")
        return values

    def contact_extras(actor: Actor, agency_id: int, client_id: int, contact_id: int) -> dict[str, Any]:
        found = runtime()
        if found is None:
            return {}
        with found.crm._reading() as conn:
            row = conn.execute("SELECT id FROM conversations WHERE client_id = ? AND contact_id = ?",
                               (client_id, contact_id)).fetchone()
        if row is None:
            return {"conversation": None}
        try:
            got = found.msg.get_conversation(actor, agency_id, client_id, row[0], mark_read=False)
        except (NotFound, Exception):   # noqa: BLE001 - no message.read: the contact page shows no conversation
            return {"conversation": None}
        return {"conversation": got["conversation"], "conversation_items": got["items"][-10:], "send_labels": SEND_LABELS}
    app.config["AGENCY_CONTACT_EXTRAS"] = contact_extras

    def client_delete(actor: Actor, agency_id: int, client_id: int, confirm_name: str) -> None:
        found = runtime()
        if found is None:
            pages_service_delete(actor, agency_id, client_id, confirm_name)
            return
        numbers.delete_client(found, actor, agency_id, client_id, confirm_name=confirm_name)
    app.config["AGENCY_CLIENT_DELETE"] = client_delete

    def provider_safe(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except ProviderError as error:
            log.warning("Messaging setup: provider call failed (%s)", error.code)
            raise Invalid(PROVIDER_TROUBLE) from None

    # ------------------------------------------------------------------ setup checklist
    def setup_values(r: Any, actor: Actor, agency_id: int, client_id: int) -> dict[str, Any]:
        with r.crm._reading() as conn:
            lines = [dict(n) for n in conn.execute("SELECT * FROM phone_numbers WHERE client_id = ? AND status = 'active' "
                                                   "ORDER BY id", (client_id,))]
            domain = conn.execute("SELECT * FROM email_domains WHERE client_id = ?", (client_id,)).fetchone()
            sender = email_send.sender_for(conn, client_id)   # 2026-12-07: the shared domain, when it is used
        domain = dict(domain) | {"records": json.loads(domain["dns_records"])} if domain else None
        texting = a2p.summary(r, actor, agency_id, client_id)
        return {"lines": lines, "domain": domain, "texting": texting, "a2p_labels": A2P_LABELS,
                "shared_sender": sender if sender is not None and sender.shared else None,
                "a2p_industries": a2p.INDUSTRIES, "a2p_positions": a2p.POSITIONS,
                "ports": porting.summary(r, actor, agency_id, client_id), "port_labels": PORT_LABELS,
                "carriers": forwarding.instructions(lines[0]["number"]) if lines else [],
                "default_textback": numbers.DEFAULT_TEXTBACK}

    def uploaded_bill() -> bytes:
        upload = request.files.get("bill")
        return upload.read(porting.MAX_BILL_BYTES + 1) if upload is not None else b""

    @app.route("/agency/c/<int:client_id>/messaging", methods=["GET", "POST"], endpoint="agency_messaging")
    @pages.guarded
    def agency_messaging(client_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        numbers.require(r, actor, agency_id, client_id)
        results = None
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            number_id = f.get("number_id", 0, type=int)
            if op == "search":
                results = provider_safe(lambda: numbers.search(r, actor, agency_id, client_id, f.get("area_code", "")))
                if not results:
                    pages.notice("No numbers are free in that area code right now. Try a nearby one.")
            else:
                done = {
                    "buy": lambda: (numbers.buy(r, actor, agency_id, client_id, f.get("number", "")), "Number bought."),
                    "routing": lambda: (numbers.update_routing(
                        r, actor, agency_id, client_id, number_id, mode=f.get("mode", ""),
                        business_phone=f.get("business_phone", ""), ring_seconds=f.get("ring_seconds", 20, type=int),
                        retell_number=f.get("retell_number", ""), textback=f.get("textback", ""),
                        recording=bool(f.get("recording")), screening=bool(f.get("screening"))), "Call routing saved."),
                    "test_call": lambda: (numbers.test_call(r, actor, agency_id, client_id, number_id),
                                          "Calling the business phone now. Let it ring: if forwarding works, the call "
                                          "comes back and the log shows it."),
                    "a2p_submit": lambda: (a2p.submit(r, actor, agency_id, client_id,
                                                      {k: f.get(k, "") for k in A2P_FIELDS}),
                                           "Texting registration sent to Twilio."),
                    "a2p_code": lambda: (a2p.resend_code(r, actor, agency_id, client_id), "A new code is on its way."),
                    "a2p_refresh": lambda: ("", "Texting registration: "
                                            + A2P_LABELS.get(a2p.refresh(r, agency_id, client_id), "checked") + "."),
                    "domain_add": lambda: (email_domains.add(r, actor, agency_id, client_id, f.get("domain", ""),
                                                             f.get("from_name", ""), f.get("local_part", "hello")),
                                           "Add the records below at the domain's DNS host, then press Check."),
                    "domain_check": lambda: ("", "Email domain: " + email_domains.check(r, actor, agency_id, client_id)
                                             .replace("verified", "verified, email can be sent") + "."),
                    "release": lambda: (numbers.release(r, actor, agency_id, client_id, number_id,
                                                        confirm=f.get("confirm", "")), "Number released."),
                    "port_submit": lambda: (porting.submit(r, actor, agency_id, client_id, f.to_dict(),
                                                           bill=uploaded_bill()),
                                            "Port request sent. Twilio emails the authorized person a form to sign."),
                    "port_refresh": lambda: ("", "Number move: " + PORT_LABELS.get(porting.refresh(
                        r, agency_id, client_id, f.get("port_id", 0, type=int)), "checked").lower() + "."),
                }.get(op)
                if done is None:
                    raise Invalid("Pick a step on the page.")
                pages.notice(provider_safe(done)[1])
                return redirect(url_for("agency_messaging", client_id=client_id))
        return pages.client_page("messaging.html", client_id, results=results,
                                 **setup_values(r, actor, agency_id, client_id))

    # ------------------------------------------------------------------ inbox
    @app.get("/agency/c/<int:client_id>/inbox", endpoint="agency_inbox")
    @pages.guarded
    def agency_inbox(client_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        channel = request.args.get("channel") if request.args.get("channel") in ("sms", "email", "call") else None
        unread = request.args.get("unread") == "1"
        page_no = request.args.get("page", 1, type=int)
        rows = r.msg.list_conversations(actor, agency_id, client_id, unread_only=unread, channel=channel, page=page_no)
        # UI revamp 3a (spec 8.6): "Waiting for you" on the plain first page; a filter shows Everyone only
        waiting = today.waiting(r.crm, actor, agency_id, client_id) if not (channel or unread) and page_no <= 1 else None
        more_waiting = (max(0, today.waiting_count(r.crm, actor, agency_id, client_id) - len(waiting))   # phase 3a review M3
                        if waiting and len(waiting) >= 20 else 0)
        return pages.client_page("inbox.html", client_id, conversations=rows, channel=channel or "", unread=unread,
                                 page_no=page_no, waiting=waiting, more_waiting=more_waiting)

    # ------------------------------------------------------------------ Stage 5: one inbox (2026-11-27)
    @app.get("/agency/answer", endpoint="agency_answer")
    @pages.guarded
    def agency_answer() -> Any:
        from gambit.crm import inbox
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        show = request.args.get("show") if request.args.get("show") in inbox.SHOWS else "waiting"
        channel = request.args.get("channel") if request.args.get("channel") in inbox.CHANNELS else ""
        chosen = request.args.get("client", type=int)
        page_no = max(1, request.args.get("page", 1, type=int) or 1)
        from gambit.crm import onboarding
        sample = onboarding.sample_id(r.crm, agency_id)   # review M4: the sample never waits for an answer
        found = inbox.answer(r.crm, actor, agency_id, show=show, client_id=chosen, channel=channel or None, page=page_no,
                             skip=frozenset({sample}) if sample else frozenset())
        if chosen is not None and all(c["id"] != chosen for c in found["clients"]):
            chosen = None   # not one of the member's businesses: the filter is ignored (and showed nothing)
        return pages.render("answer.html", rows=found["rows"], more=found["more"], businesses=found["clients"],
                            show=show, channel=channel, chosen=chosen, page_no=page_no)

    @app.post("/agency/c/<int:client_id>/inbox/<int:conversation_id>/assign", endpoint="agency_conversation_assign")
    @pages.guarded
    def agency_conversation_assign(client_id: int, conversation_id: int) -> Any:
        from gambit.crm import inbox
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        pages.notice(inbox.assign(r.crm, actor, agency_id, client_id, conversation_id, str(request.form.get("to") or "")[:80]))
        return redirect(url_for("agency_conversation", client_id=client_id, conversation_id=conversation_id))

    @app.post("/agency/c/<int:client_id>/inbox/<int:conversation_id>/messages/<int:message_id>/stop",
              endpoint="agency_message_stop")   # UI revamp 3a, spec 10: Stop it on a message still waiting
    @pages.guarded
    def agency_message_stop(client_id: int, conversation_id: int, message_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        r.msg.get_conversation(actor, agency_id, client_id, conversation_id, mark_read=False)   # 404 when not theirs
        with r.crm._reading() as conn:
            if conn.execute("SELECT 1 FROM messages WHERE id = ? AND conversation_id = ? AND client_id = ?",
                            (message_id, conversation_id, client_id)).fetchone() is None:
                abort(404)
        try:
            r.msg.stop_waiting(actor, agency_id, client_id, message_id)
            pages.notice("Stopped. It will not go.")
        except Invalid as refused:
            log.info("Stop refused for message %s", message_id)
            pages.notice(str(refused))
        return redirect(url_for("agency_conversation", client_id=client_id, conversation_id=conversation_id))

    @app.route("/agency/c/<int:client_id>/inbox/<int:conversation_id>", methods=["GET", "POST"],
               endpoint="agency_conversation")
    @pages.guarded
    def agency_conversation(client_id: int, conversation_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        typed_key = (str(session.get("sid") or getattr(actor, "id", "")), int(conversation_id))
        if request.method == "POST":
            got = r.msg.get_conversation(actor, agency_id, client_id, conversation_id, mark_read=False)
            f = request.form
            cap = app.config.get("CAPTURE")
            if f.get("channel") == "chat" and cap is not None:   # project 4: an answer in the visitor's chat window
                chat.reply(cap, actor, agency_id, client_id, conversation_id, f.get("body", ""))
                pages.notice("Sent to the chat window.")
                return redirect(url_for("agency_conversation", client_id=client_id, conversation_id=conversation_id))
            try:
                r.msg.queue(actor, agency_id, client_id, got["contact"]["id"], channel=f.get("channel", ""),
                            body=f.get("body", ""), subject=f.get("subject", ""))
            except Invalid as problem:   # review I4: the refusal shows and what was typed comes back, kept on the server
                pages.notice(str(problem))
                _remember_typed(typed_key, {"channel": f.get("channel", ""), "subject": f.get("subject", "")[:200],
                                            "body": f.get("body", "")[:20000]})
            else:
                pages.notice("Added to the send queue. It goes out within the allowed hours.")
            return redirect(url_for("agency_conversation", client_id=client_id, conversation_id=conversation_id))
        got = r.msg.get_conversation(actor, agency_id, client_id, conversation_id)
        for item in got["items"]:
            if item["kind"] == "message":
                item["pictures"] = len(json.loads(item.get("media") or "[]"))
        options = r.msg.reply_options(actor, agency_id, client_id, got["contact"]["id"])
        cap = app.config.get("CAPTURE")
        if cap is not None and any(i["kind"] == "chat" for i in got["items"]):
            options["chat"] = None if chat.is_open(cap, conversation_id) else "their chat window is closed"
        # UI revamp 3a (spec 8.6, R25): one draft card, Sol's first, else the oldest agent draft
        sol_drafts = ai_replies.suggestions(r.crm, actor, agency_id, client_id, conversation_id)
        agent_drafts = agent_drafts_for(r, actor, agency_id, client_id, conversation_id)
        draft = ({"kind": "sol", **sol_drafts[0]} if sol_drafts else
                 {"kind": "agent", **agent_drafts[-1]} if agent_drafts else None)
        # a message still waiting 60 seconds or more shows "Waiting to send until ..." and Stop it (spec 10)
        now = utc_naive(r.msg.now())
        with r.crm._reading() as conn:
            held = conn.execute(
                "SELECT o.message_id, o.send_after FROM outbox o JOIN messages m ON m.id = o.message_id WHERE "
                "o.kind = 'message' AND o.status = 'queued' AND o.client_id = ? AND m.conversation_id = ?",
                (client_id, conversation_id)).fetchall()
        waiting = {row["message_id"]: row["send_after"] for row in held
                   if utc_naive(row["send_after"]) - now >= timedelta(seconds=60)}
        from gambit.crm import inbox
        return pages.client_page("conversation.html", client_id, conv=got["conversation"], contact=got["contact"],
                                 assignment=inbox.assignment(r.crm, actor, agency_id, client_id, conversation_id),
                                 items=got["items"], options=options, outcome_labels=OUTCOME_LABELS,
                                 send_labels=SEND_LABELS, sol_actor=str(ai_replies.SOL), draft=draft,
                                 more_drafts=len(sol_drafts) + len(agent_drafts) - (1 if draft else 0),
                                 waiting=waiting, now=now, typed=_TYPED.pop(typed_key, None) or {})

    # ------------------------------------------------------------------ agents (2026-11-24)
    def agent_drafts_for(r: Any, actor: Actor, agency_id: int, client_id: int, conversation_id: int) -> list[Any]:
        from gambit.automations import agents
        try:
            return agents.drafts(r.crm, actor, agency_id, client_id, conversation_id=conversation_id)
        except Forbidden:   # only members who may send see drafts
            return []

    @app.route("/agency/c/<int:client_id>/ai-agents", methods=["GET", "POST"], endpoint="agency_ai_agents")
    @pages.guarded
    def agency_ai_agents(client_id: int) -> Any:
        from gambit.automations import agents, workflows
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            back = url_for("agency_ai_agents", client_id=client_id)
            conv = f.get("conversation", 0, type=int)
            if conv:
                back = url_for("agency_conversation", client_id=client_id, conversation_id=conv)
            if f.get("back", "").startswith("/agency/agents-hub") and workflows.ai_agents_on():   # Agents section (review M8)
                from gambit.web.agency_routes import safe_back
                back = safe_back(f.get("back"), back)
            if op == "start":   # 3e (spec 8.11, R12)
                card = f.get("card", "")
                wf = agents.start_agent(r.crm, actor, agency_id, client_id, card)
                is_list = agents.CARDS[card]["trigger"] == "list"
                pages.notice("Your agent is ready. Run it for a list on its page." if is_list else
                             "Your agent is on. It asks you before each message.")
                session["agency_notice_link"] = {"href": url_for("agency_automation", client_id=client_id, workflow_id=wf),
                                                 "text": "Open it" if is_list else "Change it"}
                return redirect(back)
            if op == "delete":   # 2026-12-11 (owner): delete an agent that is off and has nothing open
                wf = f.get("workflow", 0, type=int)
                if wf not in {a["id"] for a in agents.agents(r.crm, actor, agency_id, client_id)}:
                    abort(404)
                name = agents.delete_agent(r.crm, actor, agency_id, client_id, wf)
                pages.notice(f"{name} was deleted. The messages it sent stay in the inbox.")
                return redirect(url_for("agency_agents_hub") if workflows.ai_agents_on()
                                else url_for("agency_ai_agents", client_id=client_id))
            if op in ("on", "off"):   # 3e (spec 8.11, R19)
                wf = f.get("workflow", 0, type=int)
                if wf not in {a["id"] for a in agents.agents(r.crm, actor, agency_id, client_id)}:
                    abort(404)
                if op == "on":
                    workflows.update_workflow(r.crm, actor, agency_id, client_id, wf, active=True)
                    pages.notice("Turned on. New people start again.")
                    return redirect(back)
                got = agents.turn_off(r.crm, actor, agency_id, client_id, wf)
                pages.notice(turned_off_words(got["stopped"], got["held"]))
                session["agency_notice_undo"] = {"endpoint": "agency_ai_agents", "values": {"client_id": client_id},
                                                 "fields": {"op": "on", "workflow": wf}, "word": "Turn back on"}
                return redirect(back)
            if op == "make":
                agents.make_agent(r.crm, actor, agency_id, client_id, f.get("card", ""), f.get("name", ""),
                                  f.get("prompt", ""), f.get("channel", ""), f.get("approve") == "1",
                                  keep_going=f.get("keep_going") == "1")
                pages.notice("Agent made. It is on." if f.get("approve") == "1" else
                             "Agent made. It is off: turn it on on its Automations page when you are ready.")
                return redirect(back)
            job = f.get("job", 0, type=int)
            with r.crm._reading() as conn:
                if conn.execute("SELECT 1 FROM agent_jobs WHERE id = ? AND client_id = ? AND agency_id = ?",
                                (job, client_id, agency_id)).fetchone() is None:
                    abort(404)
            if op == "send":
                agents.send_draft(r.msg, actor, agency_id, client_id, job, f.get("body", ""), subject=f.get("subject", ""))
                pages.notice("Sent.")
            elif op == "skip":
                agents.skip_draft(r.msg, actor, agency_id, client_id, job)
                pages.notice("Skipped. The automation goes on.")
            return redirect(back)
        card = request.args.get("card", "")
        try:
            waiting = agents.drafts(r.crm, actor, agency_id, client_id)
        except Forbidden:
            waiting = []
        return pages.client_page("ai_agents.html", client_id, cards=agents.CARDS, card=agents.CARDS.get(card),
                                 made=agents.agents(r.crm, actor, agency_id, client_id), drafts=waiting,
                                 server_on=workflows.ai_agents_on(), max_prompt=workflows.MAX_PROMPT)

    @app.route("/agency/agents-hub", methods=["GET", "POST"], endpoint="agency_agents_hub")
    @pages.guarded
    def agency_agents_hub() -> Any:
        """2026-11-26: every agent across the businesses this member may see, their drafts, this month's cost, and Make
        an agent for one or more businesses. Off (404) while AI agents are off on this server."""
        from gambit.automations import agents, hub, workflows
        if not workflows.ai_agents_on():
            abort(404)
        r = rt()
        actor, agency_id, row, _rows = pages.context()
        if request.method == "POST":
            f = request.form
            if "workflow.manage" not in pages.context()[2].get("can", ROLE_ACTIONS_FOR(row)):   # review I1: staff cannot make
                abort(404)
            made = hub.make_for_clients(r.crm, actor, agency_id, f.getlist("clients", type=int), f.get("card", ""),
                                        f.get("name", ""), f.get("prompt", ""), f.get("channel", ""), f.get("approve") == "1",
                                        keep_going=f.get("keep_going") == "1")
            pages.notice(f"Made {len(made)} {'agent' if len(made) == 1 else 'agents'}." +
                         (" They ask you before each message." if f.get("approve") == "1" else
                          " They are off: turn them on when you are ready."))
            return redirect(url_for("agency_agents_hub"))
        seen = hub.overview(r.crm, actor, agency_id)
        return pages.render("agents_hub.html", hub=seen, cards=agents.CARDS, max_prompt=workflows.MAX_PROMPT)

    def _agent_fields(f: Any) -> dict[str, Any]:
        """The one page agent fields from a posted form."""
        return {"name": f.get("name", ""), "start": f.get("start", ""), "channel": f.get("channel", ""),
                "prompt": f.get("prompt", ""), "approve": f.get("approve") == "1",
                "replies": f.get("replies", 0, type=int) or 0}

    def _can_manage() -> bool:
        actor, agency_id, row, _rows = pages.context()
        return "workflow.manage" in row.get("can", ROLE_ACTIONS_FOR(row))

    @app.route("/agency/agents-hub/new", methods=["GET", "POST"], endpoint="agency_agent_new")
    @pages.guarded
    def agency_agent_new() -> Any:
        """2026-12-11: make an agent on one page: name, business, what starts it, channel, its words (the template's
        prefilled), asking before each message, replies, and a check list of what the business still lacks."""
        from gambit.automations import agents, outreach, workflows
        if not workflows.ai_agents_on():
            abort(404)
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        if not _can_manage():
            abort(404)
        if request.method == "POST":
            client_id = request.form.get("client", 0, type=int)
            if client_id not in {int(c["id"]) for c in r.crm.visible_clients(actor, agency_id)}:
                raise Invalid("Pick the business it works for.")
            values = _agent_fields(request.form)
            wf = agents.make_simple(r.crm, actor, agency_id, client_id, **values)
            pages.notice("Your agent is made. It asks you before each message." if values["approve"] else
                         "Your agent is made. It is off until you turn it on.")
            return redirect(url_for("agency_agent_page", client_id=client_id, workflow_id=wf))
        clients = r.crm.visible_clients(actor, agency_id)
        checks: dict[int, dict[str, list[tuple[str, str]]]] = {}
        with r.crm._reading() as conn:
            for c in clients:
                checks[int(c["id"])] = {ch: outreach.readiness(conn, int(c["id"]), ch) for ch in ("email", "text")}
        prompts = {key: agents.CARDS[s["card"]]["prompt"] for key, s in agents.STARTS.items()}
        chosen = request.args.get("client", 0, type=int)
        return pages.render("agent_new.html", starts=agents.STARTS, prompts=prompts, checks=checks,
                            agent_clients=clients, chosen=chosen, max_prompt=workflows.MAX_PROMPT,
                            max_replies=agents.MAX_REPLIES)

    @app.route("/agency/agents-hub/<int:client_id>/<int:workflow_id>", methods=["GET", "POST"],
               endpoint="agency_agent_page")
    @pages.guarded
    def agency_agent_page(client_id: int, workflow_id: int) -> Any:
        from gambit.automations import agents, hub, outreach, workflows
        if not workflows.ai_agents_on():
            abort(404)
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        here = url_for("agency_agent_page", client_id=client_id, workflow_id=workflow_id)
        if request.method == "POST":   # 2026-12-11: change the agent here, never in the automation editor
            if request.form.get("op") != "save" or not _can_manage():
                abort(404)
            stopped = agents.update_simple(r.crm, actor, agency_id, client_id, workflow_id, **_agent_fields(request.form))
            pages.notice("Saved." + (f" {stopped} waiting {'contact' if stopped == 1 else 'contacts'} stopped because "
                                     "the channel changed." if stopped else ""))
            return redirect(here)
        detail = hub.agent_detail(r.crm, actor, agency_id, client_id, workflow_id)
        client = r.crm.get_client(actor, agency_id, client_id)
        box = _outreach_box(r, actor, agency_id, client_id, workflow_id)
        with r.crm._reading() as conn:
            checks = outreach.readiness(conn, client_id, "email" if detail["channel"] == "email" else "text")
        if box is not None:   # what blocks outreach first, then the rest of the check list
            checks = box["problems"] + [c for c in checks if c not in box["problems"]]
        elif not detail["active"]:
            checks = [("This agent is off. Turn it on when you are ready.", "agent")] + checks
        return pages.render("agent_page.html", agent=detail, agent_client=client, here=here,
                            description=agents.describe(detail["trigger"], detail["steps"]), checks=checks,
                            starts=agents.STARTS, max_prompt=workflows.MAX_PROMPT, max_replies=agents.MAX_REPLIES,
                            triggers=workflows.TRIGGERS, outreach=box)

    def _outreach_box(r: Any, actor: Actor, agency_id: int, client_id: int, workflow_id: int) -> dict[str, Any] | None:
        """2026-12-11: the Start outreach card: None when this member may not send messages here."""
        from gambit.automations import agents, outreach
        try:
            agents._may_send(r.crm, actor, agency_id, client_id)
        except Forbidden:
            return None
        with r.crm._reading() as conn:
            found = outreach.problems(conn, agency_id, client_id, workflow_id)
            sender = outreach.sender_line(conn, client_id)
        return {"problems": found, "sender": sender,
                "recent": outreach.recent(r.msg, actor, agency_id, client_id, workflow_id)}

    @app.post("/agency/agents-hub/<int:client_id>/<int:workflow_id>/outreach", endpoint="agency_outreach_start")
    @pages.guarded
    def agency_outreach_start(client_id: int, workflow_id: int) -> Any:
        from gambit.automations import outreach, workflows
        if not workflows.ai_agents_on():
            abort(404)
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        f = request.form
        run = outreach.start(r.msg, actor, agency_id, client_id, workflow_id, f.get("email", ""),
                             first_name=f.get("first_name", ""), last_name=f.get("last_name", ""))
        return redirect(url_for("agency_outreach", client_id=client_id, workflow_id=workflow_id, run_id=run))

    @app.route("/agency/agents-hub/<int:client_id>/<int:workflow_id>/outreach/<int:run_id>", methods=["GET", "POST"],
               endpoint="agency_outreach")
    @pages.guarded
    def agency_outreach(client_id: int, workflow_id: int, run_id: int) -> Any:
        """One outreach: the first email to review and send, then the conversation, its status and Take over."""
        from gambit.automations import hub, outreach, workflows
        if not workflows.ai_agents_on():
            abort(404)
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        here = url_for("agency_outreach", client_id=client_id, workflow_id=workflow_id, run_id=run_id)
        if request.method == "POST":
            f, op = request.form, request.form.get("op", "")
            if op == "send":
                outreach.send(r.msg, actor, agency_id, client_id, workflow_id, run_id, f.get("job", 0, type=int),
                              f.get("subject", ""), f.get("body", ""))
                pages.notice("Sent. The agent answers their replies here.")
            elif op == "takeover":
                outreach.take_over(r.msg, actor, agency_id, client_id, workflow_id, run_id)
                pages.notice("You took over. The agent will not answer in this conversation.")
            elif op == "resume":
                outreach.resume(r.msg, actor, agency_id, client_id, workflow_id, run_id)
                pages.notice("The agent answers their next reply again.")
            else:
                abort(400)
            return redirect(here)
        got = outreach.view(r.msg, actor, agency_id, client_id, workflow_id, run_id)
        agent = hub.agent_detail(r.crm, actor, agency_id, client_id, workflow_id)
        client = r.crm.get_client(actor, agency_id, client_id)
        return pages.render("outreach.html", o=got, agent=agent, agent_client=client, here=here)

    def turned_off_words(stopped: int, held: int) -> str:
        """Spec 8.11: counts of zero drop their clause; the line on Turn back on follows when people were stopped."""
        people = f"{stopped} {'person' if stopped == 1 else 'people'} it was working on {'was' if stopped == 1 else 'were'} stopped"
        waiting = f"{held} waiting {'message' if held == 1 else 'messages'} did not go"
        said = " and ".join(part for part, n in ((people, stopped), (waiting, held)) if n)
        if not said:
            return "Turned off. Nobody was waiting."
        words = f"Turned off. {said[0].upper()}{said[1:]}."
        if stopped:
            words += (f" New people start again. The {stopped} stopped {'person does' if stopped == 1 else 'people do'}"
                      " not.")
        return words

    # ------------------------------------------------------------------ Sol answers texts and chats (2026-11-24)
    @app.post("/agency/c/<int:client_id>/inbox/<int:conversation_id>/sol/<int:job_id>", endpoint="agency_sol_suggestion")
    @pages.guarded
    def agency_sol_suggestion(client_id: int, conversation_id: int, job_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        if not any(s["id"] == job_id for s in ai_replies.suggestions(r.crm, actor, agency_id, client_id, conversation_id)):
            with r.crm._reading() as conn:   # handled already (a notice) or another conversation's (404)
                if conn.execute("SELECT 1 FROM ai_reply_jobs WHERE id = ? AND client_id = ? AND conversation_id = ?",
                                (job_id, client_id, conversation_id)).fetchone() is None:
                    abort(404)
            raise Invalid("This suggestion was already sent or dismissed.")
        if request.form.get("op") == "dismiss":
            ai_replies.dismiss(r.crm, actor, agency_id, client_id, job_id)
            pages.notice("Dismissed.")
        else:
            ai_replies.send_suggestion(r.msg, actor, agency_id, client_id, job_id, request.form.get("body", ""),
                                       cap=app.config.get("CAPTURE"))
            pages.notice("Sent.")
        return redirect(url_for("agency_conversation", client_id=client_id, conversation_id=conversation_id))

    @app.route("/agency/c/<int:client_id>/sol-replies", methods=["GET", "POST"], endpoint="agency_sol_replies")
    @pages.guarded
    def agency_sol_replies(client_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        numbers.require(r, actor, agency_id, client_id)   # owner and admin only (messaging.setup)
        if request.method == "POST":
            f = request.form
            ai_replies.set_settings(r.crm, actor, agency_id, client_id, mode=f.get("mode", ""), texts=f.get("texts") == "1",
                                    chat=f.get("chat") == "1", knows=f.get("knows", ""), tone=f.get("tone", ""))
            pages.notice("Saved.")
            return redirect(url_for("agency_sol_replies", client_id=client_id))
        with r.crm._reading() as conn:   # 2026-12-11: how many team replies agents and Sol learn from
            team_replies = learned_answers.count(conn, client_id)
        return pages.client_page("sol_replies.html", client_id,
                                 settings=ai_replies.get_settings(r.crm, actor, agency_id, client_id),
                                 max_knows=ai_replies.MAX_KNOWS, max_tone=ai_replies.MAX_TONE, team_replies=team_replies)

    @app.post("/agency/c/<int:client_id>/sol-replies/learn", endpoint="agency_sol_learn")
    @pages.guarded
    def agency_sol_learn(client_id: int) -> Any:
        """2026-12-11: read the client's website into a draft of "What Sol knows"; nothing is saved until Save."""
        from gambit.automations import site_learning
        from gambit.outreach.sources import live_fetcher
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        numbers.require(r, actor, agency_id, client_id)   # owner and admin only, as the settings
        settings = ai_replies.get_settings(r.crm, actor, agency_id, client_id)
        website = (request.form.get("website") or "").strip()[:300]
        learned = None
        try:
            learned = site_learning.learn(r.msg, agency_id, client_id, website,
                                          fetcher_factory=app.config.get("SITE_LEARN_FETCHER") or live_fetcher(),
                                          existing=settings.get("knows", ""), limit=ai_replies.MAX_KNOWS)
        except site_learning.NotLearned as stopped:
            pages.notice(stopped.reason)
        if learned is not None:
            settings = {**settings, "knows": learned.sheet}
            pages.notice(f"Read {len(learned.pages)} page{'s' if len(learned.pages) != 1 else ''} and kept "
                         f"{learned.kept} checked fact{'s' if learned.kept != 1 else ''}. Read the draft below, "
                         "change anything, then press Save.")
        return pages.client_page("sol_replies.html", client_id, settings=settings, learned=learned, website=website,
                                 max_knows=ai_replies.MAX_KNOWS, max_tone=ai_replies.MAX_TONE)

    @app.get("/agency/c/<int:client_id>/inbox/<int:conversation_id>/media/<int:message_id>/<int:index>",
             endpoint="agency_message_media")
    @pages.guarded
    def agency_message_media(client_id: int, conversation_id: int, message_id: int, index: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        with r.crm._reading() as conn:
            if conn.execute("SELECT 1 FROM messages WHERE id = ? AND conversation_id = ? AND client_id = ?",
                            (message_id, conversation_id, client_id)).fetchone() is None:
                abort(404)
        try:
            kind, data = sms.media_bytes(r, actor, agency_id, client_id, message_id, index)
        except ProviderError:
            abort(502)
        response = make_response(data)
        response.mimetype = kind if kind in PICTURE_TYPES else "application/octet-stream"
        if kind not in PICTURE_TYPES:
            response.headers["Content-Disposition"] = "attachment"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # ------------------------------------------------------------------ calls
    @app.get("/agency/c/<int:client_id>/calls", endpoint="agency_calls")
    @pages.guarded
    def agency_calls(client_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        show = request.args.get("show", "")
        rows = calls.list_calls(r, actor, agency_id, client_id, show=show, page=request.args.get("page", 1, type=int))
        return pages.client_page("calls.html", client_id, calls=rows, show=show if show in calls.CALL_FILTERS else "",
                                 outcome_labels=OUTCOME_LABELS)

    @app.get("/agency/c/<int:client_id>/calls/<int:call_id>/recording", endpoint="agency_call_recording")
    @pages.guarded
    def agency_call_recording(client_id: int, call_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        try:
            data = calls.recording_bytes(r, actor, agency_id, client_id, call_id)
        except ProviderError:
            abort(502)
        response = make_response(data)
        response.mimetype = "audio/mpeg"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # ------------------------------------------------------------------ usage and health
    @app.get("/agency/c/<int:client_id>/usage", endpoint="agency_client_usage")
    @pages.guarded
    def agency_client_usage(client_id: int) -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        return pages.client_page("usage.html", client_id, months=reports.client_usage(r, actor, agency_id, client_id),
                                 per_client=None)

    @app.get("/agency/usage", endpoint="agency_usage")
    @pages.guarded
    def agency_usage() -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        totals = reports.agency_usage(r, actor, agency_id)
        return pages.render("usage.html", months=totals["summary"], per_client=totals)

    @app.get("/agency/health", endpoint="agency_health")
    @pages.guarded
    def agency_health() -> Any:
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        return pages.render("health.html", health=reports.health(r, actor, agency_id))

    @app.route("/agency/health/unmatched/<int:unmatched_id>", methods=["GET", "POST"], endpoint="agency_unmatched_email")
    @pages.guarded
    def agency_unmatched_email(unmatched_id: int) -> Any:
        """Phase 2: an owner or admin opens an unmatched email (a press reads it from the bucket) or files it."""
        r = rt()
        actor, agency_id, _row, _rows = pages.context()
        item = email_inbound.unmatched_row(r, actor, agency_id, unmatched_id)
        body = None
        if request.method == "POST":
            f = request.form
            if f.get("op") == "assign":
                conv = provider_safe(lambda: email_inbound.assign_unmatched(
                    r, actor, agency_id, unmatched_id, f.get("client_id", 0, type=int), f.get("email", "")))
                pages.notice("Email filed in the contact's conversation.")
                return redirect(url_for("agency_conversation", client_id=f.get("client_id", 0, type=int),
                                        conversation_id=conv))
            if f.get("op") != "open":
                raise Invalid("Pick a step on the page.")
            body = provider_safe(lambda: email_inbound.read_unmatched(r, actor, agency_id, unmatched_id))["body"]
        return pages.render("unmatched_email.html", item=item, body=body)
