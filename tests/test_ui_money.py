"""Money (UI revamp phase 3d; spec 8.9, 10, 13). Fakes only."""

from __future__ import annotations

from test_agency_web import text
from test_money_web import env, post, world  # noqa: F401 - fixtures (Stripe set for the agency)
from ui_helpers import card_of, find_main, forms, main_choices, parse, plain_text


def invoices(env):
    return env.svc.store.connect().execute("SELECT id, status FROM invoices ORDER BY id").fetchall()


def details_named(html, summary):
    for n in parse(html).descendants():
        if n.tag == "details":
            s = next((k for k in n.descendants() if k.tag == "summary"), None)
            if s is not None and plain_text(s) == summary:
                return n
    raise AssertionError(f"no <details> {summary!r}")


LINE = {"title": "Setup", "due_date": "2026-12-15", "desc_1": "Website setup", "qty_1": "1", "unit_1": "1,500"}


# ---------------------------------------------------------------- 3d.1 op=invoice_send


def test_send_now_refuses_without_an_email_or_an_amount_and_keeps_what_was_typed(env, world):
    client, _agency, _actor, c, _money = world
    got = post(env, client, f"/agency/c/{c}/billing", op="invoice_send", to_email="", **LINE)
    assert got.status_code == 200 and "Add the email to send it to." in text(got)
    assert 'value="Website setup"' in text(got) and invoices(env) == []
    got = post(env, client, f"/agency/c/{c}/billing", op="invoice_send", to_email="ann@x.example",
               **dict(LINE, unit_1="0"))
    assert got.status_code == 200 and "Add an amount." in text(got) and invoices(env) == []


def test_send_now_makes_the_invoice_and_asks_before_sending(env, world):
    client, _agency, _actor, c, _money = world
    got = post(env, client, f"/agency/c/{c}/billing", op="invoice_send", to_email="ann@x.example", **LINE)
    [(inv, status)] = invoices(env)
    assert got.status_code == 302 and got.headers["Location"].endswith(f"/billing/invoices/{inv}?confirm=send")
    assert status == "draft"


# ---------------------------------------------------------------- 3d.2 billing page


def test_billing_page_parts_and_copy(env, world):
    client, _agency, _actor, c, _money = world
    post(env, client, f"/agency/c/{c}/billing", op="invoice", to_email="ann@x.example", **LINE)
    html = text(client.get(f"/agency/c/{c}/billing"))
    h1 = next(n for n in find_main(parse(html)).descendants() if n.tag == "h1")
    assert plain_text(h1) == "Money"
    [send] = [f for f in forms(html, f"/agency/c/{c}/billing") if "title" in f.fields]
    assert [b.words for b in send.buttons if b.words] == ["Send now", "Save as draft"]
    assert [b.value for b in send.buttons if b.words] == ["invoice_send", "invoice"]
    assert {"to_email", "due_date", "desc_1", "qty_1", "unit_1", "desc_8", "unit_8"} <= set(send.fields)
    assert any(n.attrs.get("name") == "desc_2" for n in details_named(html, "More lines").descendants())
    assert "Setup" in plain_text(card_of(html, "Waiting to be paid"))
    assert plain_text(card_of(html, "Paid"))
    retainers = details_named(html, "Monthly retainers")
    assert retainers.attrs.get("id") == "retainers"
    assert any(n.tag == "input" and n.attrs.get("value") == "retainer" for n in retainers.descendants())


def test_enter_in_the_invoice_form_sends_nothing(env, world):
    client, _agency, _actor, c, _money = world
    root = parse(text(client.get(f"/agency/c/{c}/billing")))
    [form] = [n for n in root.descendants() if n.tag == "form" and any(
        k.attrs.get("name") == "title" for k in n.descendants())]
    first = next(n for n in form.descendants() if n.tag == "button")
    assert "disabled" in first.attrs and first.attrs.get("name") is None


# ---------------------------------------------------------------- 3d.3 invoice page


def test_invoice_confirm_panel_yes_and_not_now(env, world):
    client, _agency, _actor, c, _money = world
    post(env, client, f"/agency/c/{c}/billing", op="invoice_send", to_email="ann@x.example", **LINE)
    [(inv, _status)] = invoices(env)
    url = f"/agency/c/{c}/billing/invoices/{inv}"
    html = text(client.get(url + "?confirm=send"))
    panel = card_of(html, "Send $1,500.00 to ann@x.example?")
    [yes] = [f for f in forms(html, url) if f.fields.get("op") == ["send"]]
    assert [b.words for b in yes.buttons] == ["Yes, send"]
    assert f'href="{url}?notice=draft"' in html and "Not now" in plain_text(panel)
    assert main_choices(html) <= 4
    later = client.get(url + "?notice=draft")
    assert later.status_code == 302 and later.headers["Location"].endswith(url)
    page = text(client.get(url))
    assert "Saved as a draft. Send it when you are ready." in page and "Yes, send" not in page
    assert "Send to ann@x.example" in page


def test_invoice_void_confirm_resend_copy_and_no_panel_without_an_address(env, world):
    client, _agency, _actor, c, _money = world
    post(env, client, f"/agency/c/{c}/billing", op="invoice", to_email="ann@x.example", **LINE)
    post(env, client, f"/agency/c/{c}/billing", op="invoice", to_email="", **LINE)
    (one, _s), (two, _t) = invoices(env)
    url = f"/agency/c/{c}/billing/invoices/{one}"
    post(env, client, url, op="send")
    html = text(client.get(url + "?confirm=send"))
    number = env.svc.store.connect().execute("SELECT number FROM invoices WHERE id = ?", (one,)).fetchone()[0]
    assert f"Send invoice {number} again to ann@x.example?" in html
    assert f"Void invoice {number}? It can no longer be paid." in plain_text(details_named(html, "Void"))
    assert "Yes, void" in plain_text(details_named(html, "Void"))
    bare = text(client.get(f"/agency/c/{c}/billing/invoices/{two}?confirm=send"))
    assert "Yes, send" not in bare


# ---------------------------------------------------------------- 3d.4 agency Money


def test_agency_money_numbers_and_client_rows(env, world):
    client, _agency, _actor, c, _money = world
    post(env, client, f"/agency/c/{c}/billing", op="invoice", to_email="ann@x.example", **LINE)
    [(inv, _status)] = invoices(env)
    post(env, client, f"/agency/c/{c}/billing/invoices/{inv}", op="send")   # a sent invoice is owed
    html = text(client.get("/agency/money"))
    words = plain_text(find_main(parse(html)))
    for w in ("Owed to you", "Paid this month", "Monthly recurring", "Valley Plumbing"):
        assert w in words, w
    assert f'href="/agency/c/{c}/billing"' in html


# ---------------------------------------------------------------- 3d review fixes (I1, M3, M4, M6)


def test_review_i1_not_now_checks_the_invoice_and_says_draft_only_for_drafts(env, world):
    client, agency, _actor, c, _money = world
    post(env, client, f"/agency/c/{c}/billing", op="invoice", to_email="ann@x.example", **LINE)
    [(inv, _status)] = invoices(env)
    url = f"/agency/c/{c}/billing/invoices/{inv}"
    post(env, client, url, op="send")
    client.get(url)   # the "Sent to" notice is shown
    got = client.get(url + "?notice=draft")
    assert got.status_code == 302
    assert "Saved as a draft" not in text(client.get(url))
    assert client.get(f"/agency/c/{c}/billing/invoices/999999?notice=draft").status_code == 404
    env.svc.add_member(agency, "sam@agency.com", "staff")
    staff = env.signed_in("sam@agency.com")
    staff.get("/agency")
    assert staff.get(url + "?notice=draft").status_code == 404


def test_review_m3_a_problem_in_a_later_line_opens_more_lines(env, world):
    client, _agency, _actor, c, _money = world
    got = post(env, client, f"/agency/c/{c}/billing", op="invoice_send", to_email="ann@x.example",
               **dict(LINE, desc_3="Parts", qty_3="0", unit_3="20"))
    assert got.status_code == 200 and "open" in details_named(text(got), "More lines").attrs


def test_review_m4_a_price_with_no_what_says_so(env, world):
    client, _agency, _actor, c, _money = world
    got = post(env, client, f"/agency/c/{c}/billing", op="invoice_send", to_email="ann@x.example",
               title="Setup", desc_1="", qty_1="1", unit_1="250")
    assert got.status_code == 200 and "Add what each line is for." in text(got) and invoices(env) == []


def test_review_m6_the_billing_page_has_at_most_five_main_choices(env, world):
    client, _agency, _actor, c, _money = world
    assert main_choices(text(client.get(f"/agency/c/{c}/billing"))) <= 5
