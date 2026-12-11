"""Shared sending domain (2026-12-07, spec docs/superpowers/specs/2026-12-07-shared-sending-domain-design.md): a client
with no verified domain of its own sends from the agency's shared domain (send.solwise.org), capped per day."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from gambit.crm.store import CrmStore

SHARED_COLUMNS = {("agency_messaging", "shared_domain", "''"), ("agency_messaging", "shared_status", "''"),
                  ("agency_messaging", "shared_records", "'[]'"), ("outbox", "via", "''")}


def _columns(conn: sqlite3.Connection) -> set[tuple[str, str, str]]:
    found = set()
    for table in ("agency_messaging", "outbox"):
        for r in conn.execute(f"PRAGMA table_info({table})"):
            found.add((table, r[1], r[4]))
    return found


# ------------------------------------------------------------------ Task 1: crm.db v19 (v18 went live with email threading)
def test_new_store_has_v19_columns(tmp_path):
    CrmStore(tmp_path / "crm.db")
    with closing(sqlite3.connect(tmp_path / "crm.db")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 19
        assert SHARED_COLUMNS <= _columns(conn)


def test_live_v18_file_upgrades_to_v19(tmp_path):
    path = tmp_path / "crm.db"
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.isolation_level = None
        conn.execute("INSERT INTO agencies (name, created_at) VALUES ('A', 'n')")
        conn.execute("INSERT INTO agency_messaging (agency_id, updated_at) VALUES (1, 'n')")
        for table, column, _default in SHARED_COLUMNS:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        conn.execute("PRAGMA user_version = 18")   # live crm.db: v18 has the email threading columns
    CrmStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 19
        assert SHARED_COLUMNS <= _columns(conn)
        row = conn.execute("SELECT shared_domain, shared_status, shared_records FROM agency_messaging").fetchone()
        assert row == ("", "", "[]")
    CrmStore(path)   # opening again changes nothing


# ------------------------------------------------------------------ Task 2: shared domain setup and the From choice
import pytest  # noqa: E402
from cryptography.fernet import Fernet  # noqa: E402
from messaging_support import World  # noqa: E402

from gambit.crm.errors import Invalid, NotFound  # noqa: E402
from gambit.messaging import email_domains, email_send, shared_domain  # noqa: E402
from gambit.messaging.config import MessagingConfig  # noqa: E402
from gambit.messaging.runtime import MessagingRuntime  # noqa: E402

SHARED = "send.solwise.example"


@pytest.fixture
def w(tmp_path):
    world = World(tmp_path)
    world.rt = MessagingRuntime(MessagingConfig("demo", "reply.solwise.example", None, Fernet.generate_key().decode(), None),
                                world.crm, start_worker=False)
    world.msg, world.aws = world.rt.msg, world.rt.fake_aws
    world.crm.update_client(world.owner, world.a, world.client, address="1 Main St, Fresno, CA 93721")
    world.crm.set_agency_messaging(world.a, world.rt.sealer, bucket="solwise-inbound", aws_account="1")
    world.bo = world.contact(first_name="Bo", email="bo@customer.example")
    return world


def shared_status(w, status: str) -> None:
    with w.crm.transaction() as conn:
        conn.execute("UPDATE agency_messaging SET shared_domain = ?, shared_status = ? WHERE agency_id = ?",
                     (SHARED, status, w.a))


def own_verified(w) -> None:
    email_domains.add(w.rt, w.owner, w.a, w.client, "valleyplumbing.example", "Valley Plumbing", "hello")
    w.aws.identities["valleyplumbing.example"] = "SUCCESS"
    assert email_domains.check(w.rt, w.owner, w.a, w.client) == "verified"


def sender(w):
    with w.crm._reading() as conn:
        return email_send.sender_for(conn, w.client)


def test_local_part_rules():
    assert shared_domain.local_part("Lyre Test (agent test)", 3) == "lyre-test-agent-test-3"
    assert shared_domain.local_part("(((", 7) == "client-7"
    assert shared_domain.local_part("🙂🙂", 8) == "client-8"
    assert shared_domain.local_part("Ünïcode Plumbing & Co", 9) == "unicode-plumbing-co-9"
    assert len(shared_domain.local_part("x" * 80, 12)) == 33
    assert shared_domain.local_part("Valley Plumbing", 1) != shared_domain.local_part("Valley Plumbing", 2)


def test_setup_stores_pending_and_records(w):
    records = shared_domain.setup(w.aws, w.crm, w.a, SHARED)
    kinds = {(r["type"], r["name"]) for r in records}
    assert ("CNAME", f"tok1._domainkey.{SHARED}") in kinds and ("MX", f"mail.{SHARED}") in kinds
    with w.crm._reading() as conn:
        row = conn.execute("SELECT shared_domain, shared_status FROM agency_messaging WHERE agency_id = ?", (w.a,)).fetchone()
    assert tuple(row) == (SHARED, "pending")
    with pytest.raises(Invalid):
        shared_domain.setup(w.aws, w.crm, w.a, "not a domain")


def test_check_reports_and_stores_status(w):
    with pytest.raises(NotFound):
        shared_domain.check(w.aws, w.crm, w.a)
    shared_domain.setup(w.aws, w.crm, w.a, SHARED)
    assert shared_domain.check(w.aws, w.crm, w.a) == "pending"
    w.aws.identities[SHARED] = "SUCCESS"
    assert shared_domain.check(w.aws, w.crm, w.a) == "verified"
    with w.crm._reading() as conn:
        assert conn.execute("SELECT shared_status FROM agency_messaging WHERE agency_id = ?", (w.a,)).fetchone()[0] == "verified"


def test_sender_for_prefers_own_domain(w):
    assert sender(w) is None
    shared_status(w, "verified")
    assert sender(w) == email_send.Sender("Valley Plumbing", f"valley-plumbing-{w.client}@{SHARED}", True)
    own_verified(w)
    assert sender(w) == email_send.Sender("Valley Plumbing", "hello@valleyplumbing.example", False)


def test_sender_for_ignores_pending_shared(w):
    shared_status(w, "pending")
    assert sender(w) is None


# ------------------------------------------------------------------ Task 3: sending, the daily cap and via
import email as email_lib  # noqa: E402
import email.policy  # noqa: E402

from gambit.messaging.worker import Worker  # noqa: E402


def tick(w) -> None:
    Worker(w.crm.store, w.msg, backfill_every=10**9).tick()


def last_mail(w):
    return email_lib.message_from_bytes(w.aws.sent[-1]["raw"], policy=email.policy.default)


def outbox_row(w, outbox_id: int):
    with w.crm._reading() as conn:
        return conn.execute("SELECT * FROM outbox WHERE id = ?", (outbox_id,)).fetchone()


def queue(w) -> int:
    return w.msg.queue(w.owner, w.a, w.client, w.bo, channel="email", body="Your quote is ready.", subject="Quote")


def earlier_sends(w, count: int, day: str, via: str = "shared") -> None:
    with w.crm.transaction() as conn:
        for i in range(count):
            conn.execute("INSERT INTO outbox (agency_id, client_id, contact_id, channel, send_after, status, claimed_at, "
                         "idempotency_key, created_at, via) VALUES (?, ?, ?, 'email', ?, 'sent', ?, ?, ?, ?)",
                         (w.a, w.client, w.bo, f"{day}T01:00:00", f"{day}T01:00:00+00:00", f"earlier-{day}-{i}",
                          f"{day}T01:00:00+00:00", via))


def test_shared_send_goes_out(w):
    shared_status(w, "verified")
    outbox_id = queue(w)
    tick(w)
    mail = last_mail(w)
    assert mail["From"] == f"Valley Plumbing <valley-plumbing-{w.client}@{SHARED}>"
    assert mail["Reply-To"].endswith("@reply.solwise.example")
    assert "1 Main St, Fresno, CA 93721" in mail.get_content()
    row = outbox_row(w, outbox_id)
    assert (row["status"], row["via"]) == ("sent", "shared")


def test_pending_shared_still_blocks(w):
    shared_status(w, "pending")
    with pytest.raises(Invalid) as err:
        queue(w)
    assert "email domain not verified" in str(err.value)


def test_own_domain_wins_mid_queue(w):
    shared_status(w, "verified")
    outbox_id = queue(w)
    own_verified(w)
    tick(w)
    assert last_mail(w)["From"] == "Valley Plumbing <hello@valleyplumbing.example>"
    assert outbox_row(w, outbox_id)["via"] == ""


def test_cap_holds_201st_until_next_day(w):
    shared_status(w, "verified")
    earlier_sends(w, 200, "2026-11-23")
    earlier_sends(w, 5, "2026-11-22")   # yesterday's sends never count toward today
    outbox_id = queue(w)
    tick(w)
    row = outbox_row(w, outbox_id)
    assert (row["status"], row["error"], row["send_after"]) == ("queued", email_send.SHARED_CAP_REASON, "2026-11-24T00:00:00")
    assert w.aws.sent == []
    w.clock.now = "2026-11-24T18:00:00+00:00"
    tick(w)
    assert outbox_row(w, outbox_id)["status"] == "sent" and len(w.aws.sent) == 1


def test_under_cap_sends(w):
    shared_status(w, "verified")
    earlier_sends(w, 199, "2026-11-23")
    outbox_id = queue(w)
    tick(w)
    assert outbox_row(w, outbox_id)["status"] == "sent"


def test_own_domain_has_no_cap(w):
    own_verified(w)
    earlier_sends(w, 200, "2026-11-23", via="")
    outbox_id = queue(w)
    tick(w)
    assert outbox_row(w, outbox_id)["status"] == "sent"


def test_cap_reason_text():
    assert email_send.SHARED_DAILY_CAP == 200
    assert email_send.SHARED_CAP_REASON == ("shared sending limit reached for today (200); add your own domain to send "
                                            "more")


def test_retried_shared_row_does_not_count_itself(w):
    shared_status(w, "verified")
    earlier_sends(w, 199, "2026-11-23")
    outbox_id = queue(w)
    with w.crm.transaction() as conn:   # as after a provider retry: already marked shared, queued again
        conn.execute("UPDATE outbox SET via = 'shared' WHERE id = ?", (outbox_id,))
    tick(w)
    assert outbox_row(w, outbox_id)["status"] == "sent"


# ------------------------------------------------------------------ Task 4: the Phone and email page line
from test_agency_web import AgencyEnv, text  # noqa: E402


@pytest.fixture
def web(tmp_path):
    env = AgencyEnv(tmp_path, extra_env={"GAMBIT_MESSAGING_MODE": "demo",
                                         "GAMBIT_INTEGRATIONS_KEY": Fernet.generate_key().decode()})
    agency = env.svc.create_agency("Solwise Agency", "owner@agency.com")
    client = env.signed_in("owner@agency.com")
    actor = env.owner_actor(client, "owner@agency.com")
    c = env.svc.create_client(actor, agency, name="Valley Plumbing", address="1 Main St, Fresno, CA 93721")
    rt = env.app.config["MESSAGING_RUNTIME"]
    with rt.crm.transaction() as conn:
        conn.execute("INSERT INTO agency_messaging (agency_id, shared_domain, shared_status, updated_at) "
                     "VALUES (?, ?, 'verified', 'n')", (agency, SHARED))
    return env, client, agency, actor, c, rt


def shared_line(c: int) -> str:
    return (f"Emails go out now as Valley Plumbing &lt;valley-plumbing-{c}@{SHARED}&gt;. Add your own domain for better "
            "delivery.")


def test_page_shows_shared_line(web):
    _env, client, _agency, _actor, c, _rt = web
    page = text(client.get(f"/agency/c/{c}/messaging"))
    assert shared_line(c) in page
    assert "Set up email" in page


def test_page_hides_shared_line_with_own_domain(web):
    _env, client, agency, actor, c, rt = web
    email_domains.add(rt, actor, agency, c, "valleyplumbing.example", "Valley Plumbing", "hello")
    rt.fake_aws.identities["valleyplumbing.example"] = "SUCCESS"
    email_domains.check(rt, actor, agency, c)
    page = text(client.get(f"/agency/c/{c}/messaging"))
    assert "Emails go out now as" not in page


# ------------------------------------------------------------------ Task 5: admin command shared-domain
from gambit.crm.admin import main as admin_main  # noqa: E402


def test_admin_shared_domain_prints_records_then_status(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GAMBIT_MESSAGING_MODE", "demo")
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", Fernet.generate_key().decode())

    def run(*args: str) -> int:
        return admin_main(["--db", str(tmp_path / "crm.db"), *args])

    assert run("new-agency", "--name", "A", "--owner-email", "o@a.com") == 0
    capsys.readouterr()
    assert run("shared-domain", "--agency", "1") == 1   # nothing set up yet
    assert "No shared domain" in capsys.readouterr().err
    assert run("shared-domain", "--agency", "1", "--domain", SHARED) == 0
    out = capsys.readouterr().out
    assert f"CNAME tok1._domainkey.{SHARED} tok1.dkim.amazonses.com" in out
    assert f"MX mail.{SHARED} 10 feedback-smtp.us-west-2.amazonses.com" in out
    assert run("shared-domain", "--agency", "1") == 0
    assert f"Shared domain {SHARED}: pending" in capsys.readouterr().out


def test_admin_shared_domain_needs_messaging_on(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GAMBIT_MESSAGING_MODE", "off")
    assert admin_main(["--db", str(tmp_path / "crm.db"), "new-agency", "--name", "A", "--owner-email", "o@a.com"]) == 0
    capsys.readouterr()
    assert admin_main(["--db", str(tmp_path / "crm.db"), "shared-domain", "--agency", "1", "--domain", SHARED]) == 1
    assert "Messaging is off" in capsys.readouterr().err


# ------------------------------------------------------------------ final review fixes
def test_reply_skips_cap(w):
    shared_status(w, "verified")
    earlier_sends(w, 200, "2026-11-23")
    outbox_id = queue(w)
    with w.crm.transaction() as conn:
        conn.execute("UPDATE outbox SET is_reply = 1 WHERE id = ?", (outbox_id,))
    tick(w)
    row = outbox_row(w, outbox_id)
    assert (row["status"], row["via"]) == ("sent", "shared")


def test_cap_exemptions():
    from gambit.messaging.outbox import cap_exempt
    assert cap_exempt({"is_reply": 1, "idempotency_key": "x"})
    assert cap_exempt({"is_reply": 0, "idempotency_key": "wf:9:0:email:2026-11-24T17:00:00+00:00"})   # tied to a start
    assert not cap_exempt({"is_reply": 0, "idempotency_key": "wf:9:0:email"})   # a list or other automation send
    assert not cap_exempt({"is_reply": 0, "idempotency_key": "manual-1"})


def test_setup_refuses_the_agency_main_domain(w):
    w.crm.set_agency_messaging(w.a, w.rt.sealer, sender_domain="solwise.example")
    with pytest.raises(Invalid):
        shared_domain.setup(w.aws, w.crm, w.a, "solwise.example")


def test_off_stops_shared_sending(w):
    shared_status(w, "verified")
    shared_domain.turn_off(w.crm, w.a)
    assert sender(w) is None
    with pytest.raises(NotFound):
        shared_domain.turn_off(w.crm, w.b)


def test_admin_off_switch(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GAMBIT_MESSAGING_MODE", "demo")
    monkeypatch.setenv("GAMBIT_INTEGRATIONS_KEY", Fernet.generate_key().decode())

    def run(*args: str) -> int:
        return admin_main(["--db", str(tmp_path / "crm.db"), *args])

    run("new-agency", "--name", "A", "--owner-email", "o@a.com")
    run("shared-domain", "--agency", "1", "--domain", SHARED)
    capsys.readouterr()
    assert run("shared-domain", "--agency", "1", "--off") == 0
    assert "turned off" in capsys.readouterr().out
