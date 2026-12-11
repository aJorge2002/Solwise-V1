"""Owner commands for agencies (no admin pages yet): create an agency, add, remove and limit members, register agents, and
try an agent action.

On the server:  sudo docker compose exec app python -m gambit.crm.admin new-agency --name "My Agency" --owner-email me@example.com
On the PC:      python -m gambit.crm.admin list

A member added by email joins the first time they sign in to Solwise with that (confirmed) email. Nothing here prints a
contact's details."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from contextlib import closing
from typing import Any

from gambit.crm import brand
from gambit.crm.access import Actor
from gambit.crm.errors import Forbidden, Invalid, NotFound, Queued
from gambit.crm.service import CrmService
from gambit.crm.store import CrmStore
from gambit.messaging.notify import ALERT_NUMBER, PUSH_TOPIC
from gambit.messaging.secrets import KEY_VAR, SealError, Sealer

Call = Callable[[CrmService, Actor, int, dict[str, Any]], Any]


def _kw(payload: dict[str, Any], *skip: str) -> dict[str, Any]:
    return {k: v for k, v in payload.items() if k not in skip}


# What act-as-agent can call: the payload is the method's keyword arguments, with client_id / contact_id / item_id.
AGENT_CALLS: dict[str, Call] = {
    "client.create": lambda s, a, g, p: s.create_client(a, g, **p),
    "client.update": lambda s, a, g, p: s.update_client(a, g, p["client_id"], **_kw(p, "client_id")),
    "client.set_phase": lambda s, a, g, p: s.set_phase(a, g, p["client_id"], p["phase"]),
    "client.archive": lambda s, a, g, p: s.archive_client(a, g, p["client_id"], archived=p.get("archived", True)),
    "checklist.update": lambda s, a, g, p: s.set_item_done(a, g, p["client_id"], p["item_id"], p.get("done", True)),
    "contact.create": lambda s, a, g, p: s.create_contact(a, g, p["client_id"], **_kw(p, "client_id")),
    "contact.update": lambda s, a, g, p: s.update_contact(a, g, p["client_id"], p["contact_id"],
                                                          **_kw(p, "client_id", "contact_id")),
    "contact.archive": lambda s, a, g, p: s.archive_contact(a, g, p["client_id"], p["contact_id"]),
    "contact.bulk_update": lambda s, a, g, p: s.bulk_update(a, g, p["client_id"], p["contact_ids"],
                                                            add_tags=p.get("add_tags", ()), remove_tags=p.get("remove_tags", ()),
                                                            archive=p.get("archive", False)),
    "note.create": lambda s, a, g, p: s.add_note(a, g, p["client_id"], p["contact_id"], p["body"]),
    "consent.record": lambda s, a, g, p: s.record_consent(a, g, p["client_id"], p["contact_id"],
                                                          **_kw(p, "client_id", "contact_id")),
    "tag.create": lambda s, a, g, p: s.create_tag(a, g, p["client_id"], name=p["name"], color=p.get("color", "")),
    "field.create": lambda s, a, g, p: s.create_field(a, g, p["client_id"], **_kw(p, "client_id")),
    "field.set_value": lambda s, a, g, p: s.set_field_value(a, g, p["client_id"], p["contact_id"], p["field_id"], p["value"]),
    "template.apply": lambda s, a, g, p: s.apply_template(a, g, p["client_id"], p["template_id"]),
}


def _ids(text: str) -> list[int]:
    return [int(x) for x in (text or "").replace(" ", "").split(",") if x]


def _list(svc: CrmService) -> None:
    with closing(svc.store.connect()) as conn:
        for agency in conn.execute("SELECT * FROM agencies ORDER BY id"):
            clients = conn.execute("SELECT COUNT(*) FROM client_accounts WHERE agency_id = ?", (agency["id"],)).fetchone()[0]
            print(f"#{agency['id']} {agency['name']} ({agency['kind']}), {clients} clients")
            for m in conn.execute("SELECT * FROM members WHERE agency_id = ? ORDER BY id", (agency["id"],)):
                joined = "joined" if m["user_id"] else "not yet signed in"
                scope = "all clients" if m["all_clients"] else "some clients"
                print(f"   {m['role']:<6} {m['email']:<40} {joined}, {scope}")
            for g in conn.execute("SELECT * FROM agents WHERE agency_id = ? ORDER BY id", (agency["id"],)):
                print(f"   agent #{g['id']} {g['name']} [{g['status']}] {', '.join(json.loads(g['allowed_actions']))}")


def _shared_domain(svc: CrmService, agency_id: int, domain: str | None, *, off: bool = False) -> int:
    from gambit.messaging import shared_domain
    if off:
        try:
            shared_domain.turn_off(svc, agency_id)
        except NotFound:
            print("No shared domain is set up for this agency.", file=sys.stderr)
            return 1
        print("Shared sending turned off. Clients without their own domain cannot email until it is set up again.")
        return 0
    from gambit.messaging.config import MessagingConfig
    from gambit.messaging.runtime import MessagingRuntime
    config = MessagingConfig.from_env(os.environ)
    if not config.on:
        print("Messaging is off here (GAMBIT_MESSAGING_MODE). Nothing was changed.", file=sys.stderr)
        return 1
    aws = MessagingRuntime(config, svc, start_worker=False).providers(agency_id).aws
    if domain:
        for record in shared_domain.setup(aws, svc, agency_id, domain):
            print(f"{record['type']} {record['name']} {record['value']}" + (f"  ({record['note']})" if record.get("note") else ""))
        print("Add these records at the DNS host, then run this again without --domain to check.")
        return 0
    try:
        status = shared_domain.check(aws, svc, agency_id)
    except NotFound:
        print("No shared domain is set up for this agency. Run it with --domain first.", file=sys.stderr)
        return 1
    with svc._reading() as conn:
        name = conn.execute("SELECT shared_domain FROM agency_messaging WHERE agency_id = ?", (agency_id,)).fetchone()[0]
    print(f"Shared domain {name}: {status}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m gambit.crm.admin", description=__doc__.splitlines()[0])
    parser.add_argument("--db", help="crm.db path (default: beside gambit.db, or GAMBIT_CRM_DB_PATH)")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new-agency", help="create an agency and its owner")
    new.add_argument("--name", required=True)
    new.add_argument("--owner-email", required=True)
    new.add_argument("--kind", choices=("agency", "business"), default="agency")
    add = sub.add_parser("add-member", help="add a member by email (they join on first sign-in)")
    add.add_argument("--agency", type=int, required=True)
    add.add_argument("--email", required=True)
    add.add_argument("--role", choices=("owner", "admin", "staff", "client"), required=True)
    rem = sub.add_parser("remove-member")
    rem.add_argument("--agency", type=int, required=True)
    rem.add_argument("--email", required=True)
    lim = sub.add_parser("limit-member", help="limit a staff member to client ids (empty = every client)")
    lim.add_argument("--agency", type=int, required=True)
    lim.add_argument("--email", required=True)
    lim.add_argument("--clients", default="")
    sub.add_parser("list", help="agencies, members and agents (no contact details)")
    agent = sub.add_parser("add-agent", help="register an AI agent and what it may do")
    agent.add_argument("--agency", type=int, required=True)
    agent.add_argument("--name", required=True)
    agent.add_argument("--purpose", default="")
    agent.add_argument("--actions", required=True, help="comma separated, e.g. contact.create,note.create")
    agent.add_argument("--clients", default="", help="client ids it may see (empty = every client)")
    msg = sub.add_parser("set-messaging", help="the agency's Twilio and AWS settings (stored sealed); env:NAME reads a variable")
    msg.add_argument("--agency", type=int, required=True)
    for flag in ("twilio-sid", "twilio-token", "aws-key", "aws-secret", "aws-account", "bucket", "sender-domain",
                 "sender-email", "primary-profile"):
        msg.add_argument(f"--{flag}")
    msg.add_argument("--alert-phone", help="your mobile, e.g. +18055550123: texted when an agent hands over (empty = off)")
    msg.add_argument("--alert-from", help="the agency's own Twilio number the alert texts come from, e.g. +18885550123")
    msg.add_argument("--alert-push", help="a private ntfy.sh topic (16 to 64 letters, digits, - or _): a free phone push "
                                         "when an agent hands over (empty = off)")
    stp = sub.add_parser("set-stripe", help="the agency's own Stripe keys for invoices (stored sealed); env:NAME reads a variable")
    stp.add_argument("--agency", type=int, required=True)
    stp.add_argument("--key", default="")
    stp.add_argument("--webhook-secret", default="")
    stp.add_argument("--markup", type=int)
    ret = sub.add_parser("set-retell", help="the agency's Retell API key (stored sealed); env:NAME reads a variable")
    ret.add_argument("--agency", type=int, required=True)
    ret.add_argument("--key", required=True)
    shd = sub.add_parser("shared-domain", help="the agency's shared sending domain (2026-12-07): --domain sets it up and "
                                               "prints its DNS records; without --domain, checks whether it is verified")
    shd.add_argument("--agency", type=int, required=True)
    shd.add_argument("--domain", default=None, help="e.g. send.solwise.org")
    shd.add_argument("--off", action="store_true", help="stop shared sending now")
    show = sub.add_parser("show-messaging", help="the agency's messaging settings, secrets masked")
    show.add_argument("--agency", type=int, required=True)
    sus = sub.add_parser("suspend-agency", help="turn off an agency's public pages and sending (members see a notice)")
    sus.add_argument("--agency", type=int, required=True)
    sus.add_argument("--reason", default="")
    uns = sub.add_parser("unsuspend-agency", help="turn a suspended agency back on")
    uns.add_argument("--agency", type=int, required=True)
    lims = sub.add_parser("set-limits", help="an agency's client and contact limits (open sign-up: 3 and 500 for 14 days)")
    lims.add_argument("--agency", type=int, required=True)
    lims.add_argument("--clients", type=int)
    lims.add_argument("--contacts", type=int)
    lims.add_argument("--reset", action="store_true", help="back to the new agency rule")
    rep_ = sub.add_parser("abuse-reports", help="reports visitors sent from public pages (newest first)")
    rep_.add_argument("--all", action="store_true", help="closed ones too")
    close = sub.add_parser("close-abuse-report", help="mark a report as dealt with")
    close.add_argument("--id", type=int, required=True)
    sub.add_parser("domains", help="agencies' custom domains and their status (white label)")
    con = sub.add_parser("connect-domain", help="after adding the hostname at Cloudflare: serve it with the agency's brand")
    con.add_argument("host")
    con.add_argument("--agency", type=int, default=None, help="the agency you checked owns this domain")
    dis = sub.add_parser("disconnect-domain", help="stop serving a custom domain (it goes back to waiting)")
    dis.add_argument("host")
    act = sub.add_parser("act-as-agent", help="call the CRM as an agent, to try the rules and approvals")
    act.add_argument("--agency", type=int, required=True)
    act.add_argument("--agent", type=int, required=True)
    act.add_argument("--action", required=True)
    act.add_argument("--json", default="{}", help="the call's arguments as JSON")
    args = parser.parse_args(argv)

    svc = CrmService(CrmStore(args.db))
    try:
        if args.command == "new-agency":
            print(f"Agency #{svc.create_agency(args.name, args.owner_email, args.kind)} created. The owner joins on first sign-in.")
        elif args.command == "add-member":
            svc.add_member(args.agency, args.email, args.role)
            print("Member added. They join the first time they sign in with that email.")
        elif args.command == "remove-member":
            svc.remove_member(args.agency, args.email)
            print("Member removed.")
        elif args.command == "limit-member":
            svc.limit_member(args.agency, args.email, _ids(args.clients))
            print("Done.")
        elif args.command == "list":
            _list(svc)
        elif args.command == "add-agent":
            agent_id = svc.register_agent_admin(args.agency, name=args.name, purpose=args.purpose,
                                                allowed_actions=[a.strip() for a in args.actions.split(",") if a.strip()],
                                                client_ids=_ids(args.clients))
            print(f"Agent #{agent_id} registered.")
        elif args.command == "set-messaging":
            values = {}
            for name in ("twilio_sid", "twilio_token", "aws_key", "aws_secret", "aws_account", "bucket", "sender_domain",
                         "sender_email", "primary_profile", "alert_phone", "alert_from", "alert_push"):
                raw = getattr(args, name)
                if raw is None:
                    continue
                if raw.startswith("env:"):
                    raw = os.environ.get(raw[4:], "")
                    if not raw:
                        print(f"The variable for --{name.replace('_', '-')} is empty.", file=sys.stderr)
                        return 1
                if name in ("alert_phone", "alert_from") and raw and not ALERT_NUMBER.fullmatch(raw):
                    print(f"--{name.replace('_', '-')} must look like +18055550123.", file=sys.stderr)
                    return 1
                if name == "alert_push" and raw and not PUSH_TOPIC.fullmatch(raw):
                    print("--alert-push must be 16 to 64 letters, digits, - or _.", file=sys.stderr)
                    return 1
                values[name] = raw
            sealer = Sealer(os.environ.get(KEY_VAR))
            svc.set_agency_messaging(args.agency, sealer, **values)
            print("Saved. Secrets are stored sealed.")
        elif args.command == "shared-domain":
            return _shared_domain(svc, args.agency, args.domain, off=args.off)
        elif args.command == "set-stripe":
            values = {}
            for name in ("key", "webhook_secret"):
                raw = getattr(args, name) or ""
                if raw.startswith("env:"):
                    raw = os.environ.get(raw[4:], "")
                    if not raw:
                        print(f"The variable for --{name.replace('_', '-')} is empty.", file=sys.stderr)
                        return 1
                values[name] = raw
            from gambit.money import billing
            billing.set_stripe(svc, Sealer(os.environ.get(KEY_VAR)), args.agency, key=values["key"],
                               webhook_secret=values["webhook_secret"], markup=args.markup)
            print("Saved. The keys are stored sealed.")
        elif args.command == "set-retell":
            raw = args.key
            if raw.startswith("env:"):
                raw = os.environ.get(raw[4:], "")
                if not raw:
                    print("The variable for --key is empty.", file=sys.stderr)
                    return 1
            from gambit.results import retell
            retell.set_key(svc, Sealer(os.environ.get(KEY_VAR)), args.agency, raw)
            print("Saved. The key is stored sealed.")
        elif args.command == "show-messaging":
            for key, value in svc.agency_messaging_masked(args.agency, Sealer(os.environ.get(KEY_VAR))).items():
                print(f"{key:<16} {value or '-'}")
        elif args.command == "suspend-agency":
            svc.suspend_agency(args.agency, args.reason)
            print("Suspended. Its public pages say not available and nothing is sent.")
        elif args.command == "unsuspend-agency":
            svc.unsuspend_agency(args.agency)
            print("Back on.")
        elif args.command == "set-limits":
            svc.set_agency_limits(args.agency, clients=args.clients, contacts=args.contacts, reset=args.reset)
            status = svc.agency_status(args.agency)
            print(f"Limits now: clients {status['max_clients'] if status['max_clients'] is not None else 'none'}, "
                  f"contacts {status['max_contacts'] if status['max_contacts'] is not None else 'none'}.")
        elif args.command == "abuse-reports":
            reports = svc.abuse_reports(include_closed=args.all)
            for r in reports:
                where = f"agency #{r['agency_id']}" if r["agency_id"] else "agency unknown"
                print(f"#{r['id']} {r['created_at'][:16]} [{r['status']}] {where} {r['reason']}: {r['page_url']}")
                if r["details"]:
                    print(f"     {r['details']}")
                if r["email"]:
                    print(f"     reply to: {r['email']}")
            if not reports:
                print("No reports.")
        elif args.command == "close-abuse-report":
            svc.close_abuse_report(args.id)
            print("Closed.")
        elif args.command == "domains":
            for row in brand.all_domains(svc):
                print(f"{row['host']}  {row['status']}  agency #{row['agency_id']} {row['agency_name']}")
        elif args.command == "connect-domain":
            if args.agency is None:   # 2026-11-24 review: name the agency you checked owns the domain
                print("Add --agency <id>: the agency you checked owns this domain (see the domains list).", file=sys.stderr)
                return 2
            brand.connect_domain(svc, args.host, args.agency)
            print(f"{args.host} is connected for agency #{args.agency}. Solwise now serves it with that agency's brand.")
        elif args.command == "disconnect-domain":
            brand.disconnect_domain(svc, args.host)
            print(f"{args.host} is back to waiting. Solwise no longer trusts it.")
        elif args.command == "act-as-agent":
            call = AGENT_CALLS.get(args.action)
            if call is None:
                print(f"Unknown action. Try one of: {', '.join(sorted(AGENT_CALLS))}", file=sys.stderr)
                return 2
            try:
                payload = json.loads(args.json)
            except json.JSONDecodeError:
                print("--json is not valid JSON.", file=sys.stderr)
                return 2
            result = call(svc, Actor.agent(args.agent), args.agency, payload)
            print("Done." + (f" Result: {result}" if isinstance(result, (int, dict)) and result is not True else ""))
    except SealError as problem:
        print(str(problem), file=sys.stderr)
        return 1
    except Queued as queued:
        print(f"Queued for approval #{queued.approval_id}. Approve or reject it on the Approvals page.")
    except Invalid as problem:
        print(str(problem), file=sys.stderr)
        return 1
    except (NotFound, Forbidden):
        print("Not found, or not allowed.", file=sys.stderr)
        return 1
    except (KeyError, TypeError) as problem:
        print(f"That call is missing something: {problem}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
