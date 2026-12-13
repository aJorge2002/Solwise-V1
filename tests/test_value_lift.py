"""Value lift (2026-11-26): the lead audit page, Won to paid, what Solwise did for a client, GoHighLevel import. Fakes."""

from __future__ import annotations

import json

import pytest

from gambit.crm import csvio
from gambit.outreach.optout import make_audit_token, read_audit_token
from gambit.outreach.render import render
from gambit.outreach.buyers import RunInputs
from gambit.results import report
from test_agency_web import text
from test_one_product import env  # noqa: F401  (fixture: outreach with Claude, open agency sign up)
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import setup_run


def test_audit_token_round_trip_and_no_dash():
    token = make_audit_token("owner-1", 42, "s")
    assert read_audit_token(token, "s") == ("owner-1", 42) and "-" not in token.split(".")[1]
    assert read_audit_token(token, "other") is None and read_audit_token("junk", "s") is None


def test_audit_link_goes_in_the_email_only_when_given():
    inputs = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5)
    sender = {"business_name": "Clear View", "sender_name": "Sam", "postal_address": "1 Main St"}
    with_link = render(sender, inputs, {"organization": "Altec Roofing"}, "Hi", "Body.", unsubscribe_url="https://x/u",
                       audit_url="https://x/a/abc.def")
    assert "What we found about Altec Roofing: https://x/a/abc.def" in with_link.text
    assert "What we found" not in render(sender, inputs, {"organization": "A"}, "Hi", "Body.", unsubscribe_url="u").text


def test_audit_page_shows_the_brief_and_is_private_by_token(env):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "Include the link" in page and "/a/" not in page   # 2026-12-13 (Part 4): the link is the user's choice
    client.post(f"/work/outreach/drafts/{did}/audit-link", data={"csrf": csrf, "include": "1"})
    page = text(client.get(f"/work/outreach/runs/{run_id}"))
    assert "what Solwise found about Altec Roofing" in page and "/a/" in page
    secret = env.app.config["OUTREACH_OPTOUT_SECRET"]()
    anon = env.app.test_client()
    audit = anon.get(f"/a/{make_audit_token(owner, pid, secret)}")
    assert audit.status_code == 200 and "noindex" in audit.headers.get("X-Robots-Tag", "")
    html = text(audit)
    assert "Called three times and never got a call back" in html and "4.6 stars from 212 reviews on Yelp" in html
    assert "office@altec.example" not in html
    assert anon.get(f"/a/{make_audit_token(owner, pid, 'wrong')}").status_code == 404


def test_won_with_a_price_makes_the_pay_link(env, monkeypatch):
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    client.post("/agency/start", data={"csrf": csrf, "name": "Valley Marketing"})
    pid, _ = add_lead(store, owner, run_id, email="office@altec.example")
    made = []
    from gambit.money import billing
    monkeypatch.setitem(env.app.config, "MONEY", object())
    monkeypatch.setattr(billing, "create_retainer", lambda *a, **k: made.append(k) or 1)
    assert "Monthly price in USD" in text(client.get(f"/work/outreach/runs/{run_id}"))
    client.post(f"/work/outreach/prospects/{pid}/won", data={"csrf": csrf, "monthly": "300"})
    assert made and made[0]["monthly"] == "300" and made[0]["name"].endswith("for Altec Roofing")


def test_what_solwise_did_lists_recorded_wins_only():
    n = {"ai_calls": 3, "ai_replies": 0, "agent_sent": 5, "bookings": 2, "completed": 0, "reviews_asked": 4, "deals_won": 0}
    assert report.wins(n) == [(3, "calls answered by the AI receptionist"), (5, "follow ups sent by AI agents"),
                              (2, "jobs booked online"), (4, "customers asked for a review")]
    found = {"numbers": {**{k: 0 for k, _ in report.LABELS}, "won_cents": 0, **n}, "client": {"name": "Valley"},
             "start": "2026-11-01", "end": "2026-12-01"}
    assert "What we did for you:" in report.as_text(found) and "5 follow ups sent by AI agents" in report.as_text(found)


def test_gohighlevel_export_maps_tags_and_do_not_disturb():
    headers = ["Contact Id", "First Name", "Last Name", "Business Name", "Phone", "Email", "Created", "Last Activity",
               "Tags", "DND"]
    mapping = csvio.guess_mapping(headers)
    assert mapping[8] == "tags_comma" and mapping[9] == "dnd" and 0 not in mapping and 6 not in mapping
    from gambit.crm.service import CrmService
    data = ("Contact Id,First Name,Last Name,Business Name,Phone,Email,Created,Last Activity,Tags,DND\n"
            'abc123,Ann,Lee,Lee Roofing,559-555-0101,ann@x.example,2026-01-01,2026-02-01,"roofing, vip",true\n').encode()
    _h, _m, records, _merged, problems = CrmService.parse_import(data, None)
    assert not problems and records[0]["tags"] == ["roofing", "vip"]
    assert records[0]["consent"] == {"email": "opted_out", "sms": "opted_out", "call": "opted_out"}
    assert "Contact Id" not in records[0]["fields"]


# ---- review fixes (2026-11-26)
def test_review_i1_a_dashed_business_name_never_enters_the_footer():
    inputs = RunInputs("AI receptionist", (), ("33418",), "trades", (), "a call", 5)
    text_ = render({"business_name": "B", "sender_name": "S", "postal_address": "A"}, inputs, {"organization": "A-1 Roofing"},
                   "Hi", "Body.", unsubscribe_url="u", audit_url="https://x/a/1.2").text
    assert "What we found about your business: https://x/a/1.2" in text_ and "A-1" not in text_


def test_review_i2_a_lone_contact_id_column_is_not_gohighlevel():
    mapping = csvio.guess_mapping(["Contact ID", "First Name", "Created", "Tags"])
    assert mapping[2] == "field:Created" and mapping[3] == "tags"


def _import(rows):
    from gambit.crm.service import CrmService
    data = ("Contact Id,First Name,Email,Email Opt In,Last Activity,DND\n" + rows).encode()
    return CrmService.parse_import(data, None)[2]


def test_review_i3_i4_dnd_always_wins():
    rec = _import("a1,Ann,ann@x.example,yes,2026-01-01,true\n")[0]
    assert rec["consent"] == {"email": "opted_out", "sms": "opted_out", "call": "opted_out"}
    assert _import("a2,Bo,bo@x.example,,2026-01-01,enabled\n")[0]["consent"]["sms"] == "opted_out"
    merged = _import("a3,Cy,cy@x.example,,2026-01-01,true\na4,Cy,cy@x.example,yes,2026-01-01,false\n")
    assert len(merged) == 1 and merged[0]["consent"]["email"] == "opted_out"


def test_review_m6_waiting_for_approval_is_not_answered():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE ai_reply_jobs (client_id, status, reason, updated_at)")
    conn.executemany("INSERT INTO ai_reply_jobs VALUES (1, 'sent', ?, '2026-11-10T00:00:00')",
                     [("sent by a member",), ("waiting for a member's approval",)])
    assert report._count(conn, report.AI_REPLIES_SQL.format(between="substr(updated_at, 1, 19) >= ? AND "
                                                                      "substr(updated_at, 1, 19) < ?"),
                         1, "2026-11-01", "2026-12-01") == 1
