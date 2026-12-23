"""Email review (2026-12-13, Part 4 of the owner's screenshot fixes).

A short first email from the free writer (one sourced observation, one relevant offer, one simple question); the message
first, then a labelled Preview full email with exactly what the recipient gets; long links wrap; Copy says what it
copies; the link to what Solwise found is the user's explicit choice; editing, approving and sending stay apart.
Fictional businesses only; the free writer runs with paid keys unset."""

from __future__ import annotations

import html as htmllib
import re
from pathlib import Path

from test_fit_reason import INPUTS, SENDER, lead, pro
from test_one_product import env  # noqa: F401  (fixture: outreach with Claude, open agency sign up)
from test_outreach_pro_web import add_lead, owner_of
from test_outreach_web import setup_run, text

from gambit.outreach import runs
from gambit.outreach.checks import copy_problems
from gambit.outreach.drafting import build_packet, offline_write
from gambit.outreach.textrules import intent_claims, need_claims, word_count
from gambit.web.outreach_routes import ENDPOINTS

STATIC = Path(__file__).resolve().parents[1] / "src" / "gambit" / "web" / "static"
LONG = "https://clickhere.example/" + "a" * 180


def test_the_free_writer_writes_a_short_first_email_with_one_observation_offer_and_question():
    for p in (pro(lead(signals=[{"text": "", "quote": "ClickIQ is Click Here Digital's reporting platform.",
                                 "source_url": LONG}])),
              pro(lead(needs=[{"fits": True, "gap": "No way to book a job online. Every booking needs a phone call.",
                               "source_url": LONG}]))):
        packet = build_packet(SENDER, INPUTS, p)
        draft = offline_write(packet)
        body = draft["body"]
        assert word_count(body) <= 80 and body.count("?") == 1 and body.strip().endswith("?")
        assert "I wondered" not in body and "http" not in body
        assert [u for u in draft["facts_used"] if u.startswith("R")] == [packet["lead_fact"]]   # one sourced observation
        assert intent_claims(body) == [] and need_claims(body) == []
        assert copy_problems(packet, draft, SENDER, p) == []


def test_a_free_search_writes_with_the_free_writer_even_where_paid_keys_are_set():
    class Paid:   # stands in for a configured AI writer; a free search must not call it
        def write(self, *a, **k):
            raise AssertionError("the paid writer was called on a free search")
    deps = runs.RunDeps(config=None, ledger=None, limits=None, candidates=None, fetcher_factory=None, writer=Paid())
    assert runs.for_search(deps, INPUTS).writer is None


def review_page(env):  # noqa: F811
    client = env.signed_in("owner@agency.com")
    csrf, run_id = setup_run(env, client)
    owner, store = owner_of(env, run_id)
    pid, did = add_lead(store, owner, run_id, email="office@altec.example")
    store.set_draft(owner, did, status="proposed", body=f"Your listing at {LONG} says calls go unanswered. Would a short call work?")
    return client, csrf, run_id, did, text(client.get(f"/work/outreach/runs/{run_id}"))


def panel(html, did):
    return re.search(rf'<div class="ui-buyer-panel">(?:(?!ui-buyer-panel).)*?id="email-{did}".*?Pick the email', html, re.S).group(0)


def test_the_message_comes_first_then_a_labelled_preview_of_exactly_what_they_get(env):  # noqa: F811
    _c, _csrf, _run, did, html = review_page(env)
    p = panel(html, did)
    assert p.index(f'id="body-{did}"') < p.index("<summary>Preview full email</summary>") < p.index(f'id="email-{did}"')
    full = htmllib.unescape(re.search(rf'<pre class="ui-lead-text" id="email-{did}">(.*?)</pre>', p, re.S).group(1))
    for part in ("Clear View Windows", "1 Main Street, Fresno, CA 93721", "This email is an advertisement from",
                 "reply unsubscribe or use this link: http", "/u/"):
        assert part in full, part
    assert "<dt class=\"ui-lead-k\">To</dt><dd class=\"ui-lead-v\">office@altec.example</dd>" in p


def test_copy_buttons_say_what_they_copy(env):  # noqa: F811
    _c, _csrf, _run, did, html = review_page(env)
    p = panel(html, did)
    assert re.search(rf'data-copy="body-{did}">Copy message only</button>', p)
    assert re.search(rf'data-copy="email-{did}">Copy full email text</button>', p)
    body = htmllib.unescape(re.search(rf'id="body-{did}">(.*?)</pre>', p, re.S).group(1))
    assert body.startswith("Your listing at") and "unsubscribe" not in body
    js = (STATIC / "outreach.js").read_text(encoding="utf-8")
    assert "source.textContent" in js   # Copy takes the text shown in the box it names, nothing more


def test_long_links_wrap_instead_of_widening_the_page(env):  # noqa: F811
    _c, _csrf, _run, did, html = review_page(env)
    assert LONG in html
    css = (STATIC / "leads.css").read_text(encoding="utf-8")
    assert re.search(r"\.ui-buyer-panel \.ui-lead-text\{[^}]*white-space:pre-wrap[^}]*overflow-wrap:anywhere", css)


def test_the_link_to_what_solwise_found_is_an_explicit_choice(env):  # noqa: F811
    client, csrf, run_id, did, html = review_page(env)
    assert "work_outreach_audit_choice" in ENDPOINTS
    full = lambda h: re.search(rf'id="email-{did}">(.*?)</pre>', h, re.S).group(1)  # noqa: E731
    assert "What we found about" not in full(html) and ">Include the link</button>" in html   # off until chosen
    assert "/u/" in full(html)   # the unsubscribe link does not depend on it
    client.post(f"/work/outreach/drafts/{did}/audit-link", data={"csrf": csrf, "include": "1"})
    on = text(client.get(f"/work/outreach/runs/{run_id}"))
    link = re.search(r"What we found about Altec Roofing: (\S+/a/\S+)", full(on)).group(1)
    assert client.get("/" + link.split("://", 1)[1].split("/", 1)[1]).status_code == 200   # signed link opens
    assert ">Leave the link out</button>" in on and "/u/" in full(on)
    client.post(f"/work/outreach/drafts/{did}/audit-link", data={"csrf": csrf, "include": "0"})
    assert "What we found about" not in full(text(client.get(f"/work/outreach/runs/{run_id}")))
    assert client.post(f"/work/outreach/drafts/{did}/audit-link", data={"csrf": "wrong", "include": "1"}).status_code == 403


def test_editing_approving_and_sending_stay_apart(env):  # noqa: F811
    _c, _csrf, _run, did, html = review_page(env)
    p = panel(html, did)
    edit, approve = p.index("<summary>Edit</summary>"), p.index(">Approve</h4>")
    assert edit < approve and p.index(f"/drafts/{did}/accept") > approve
    assert "Saving sends nothing" in p and "accepted emails go out only when you press Send." in p   # 2026-12-22: Send follows the list
    assert "/send" not in p   # sending is never inside one email's review
