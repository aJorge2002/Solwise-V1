"""Addresses a business publishes in less common page formats (fictional sites only)."""
from gambit.outreach.contacts import review
from gambit.outreach.htmlparse import parse

ROOT = "https://orchard.test/"


def cf(address: str, key: int = 0x2A) -> str:
    """The hex form Cloudflare's email protection writes into data-cfemail."""
    return f"{key:02x}" + "".join(f"{ord(ch) ^ key:02x}" for ch in address)


def emails(html, url=ROOT, organization="Orchard"):
    return [(c["email"], c["method"], bool(c.get("other_domain"))) for c in
            review([parse(url, html)], organization, "window cleaning")["contacts"] if c["email"]]


def test_cloudflare_protected_address_is_decoded():
    html = f'<p>Email us: <span class="__cf_email__" data-cfemail="{cf("office@orchard.test")}">[email&#160;protected]</span></p>'
    assert emails(html) == [("office@orchard.test", "Page text", False)]


def test_cloudflare_protected_link_is_decoded():
    html = f'<p><a href="/cdn-cgi/l/email-protection#{cf("hello@orchard.test")}">Write to us</a></p>'
    assert emails(html) == [("hello@orchard.test", "Email link", False)]


def test_hidden_or_broken_cloudflare_value_is_ignored():
    hidden = f'<div style="display:none"><span data-cfemail="{cf("trap@orchard.test")}">[email protected]</span></div>'
    broken = '<p><span data-cfemail="zz12">[email protected]</span></p>'
    short = '<p><span data-cfemail="2a">[email protected]</span></p>'
    assert emails(hidden) == emails(broken) == emails(short) == []


def test_same_domain_inbox_in_page_data():
    html = """<p>Visit our shop.</p><script>window.site = {"footerEmail":"hello@orchard.test",
              "contactEmail":"office@orchard.test", "adminEmail":"admin@orchard.test", "user":"mail@orchard.test"};</script>"""
    # an administrator's or a login's address is not one the business publishes for customers
    assert sorted(emails(html)) == [("hello@orchard.test", "In the page's data", False),
                                    ("office@orchard.test", "In the page's data", False)]


def test_page_data_never_gives_personal_other_domain_or_noise():
    html = """<script>var d = {"email":"ana.cole@orchard.test", "contactEmail":"info@other-shop.test",
              "dsn":"https://abc123@o1.ingest.sentry.test/1", "email2":"user@domain.com",
              "privacyEmail":"privacy@orchard.test", "sender":"noreply@orchard.test", "logo":"logo@2x.png"};</script>"""
    assert emails(html) == []


def test_page_data_with_many_addresses_is_a_directory_not_the_business():
    rows = ",".join(f'{{"email":"info{n}@orchard.test"}}' for n in range(3)) + ',{"email":"sales@orchard.test"}'
    rows += ',{"email":"events@orchard.test"},{"email":"office@orchard.test"},{"email":"hello@orchard.test"}'
    assert emails(f"<script>var stores = [{rows}];</script>") == []


def test_inbox_shown_on_page_is_not_repeated_from_page_data():
    html = '<p>hello@orchard.test</p><script>{"footerEmail":"hello@orchard.test"}</script>'
    assert emails(html) == [("hello@orchard.test", "Page text", False)]


def test_free_mailbox_named_for_the_brand_is_kept_for_review():
    found = emails("<p>Questions? wrenandmoss@gmail.com</p>",
                   url="https://wrenandmoss.test/", organization="Wren and Moss")
    assert found == [("wrenandmoss@gmail.com", "Page text", True)]


def test_free_mailbox_not_named_for_the_brand_is_dropped():
    assert emails("<p>Questions? someone.unrelated@gmail.com</p>", url="https://wrenandmoss.test/",
                  organization="Wren and Moss") == []
    # A short brand is too common a word to tie a mailbox to the business.
    assert emails("<p>Questions? dotcakes@gmail.com</p>", url="https://dot.test/", organization="Dot") == []


def test_office_manager_first_for_office_services():
    html = """<p>Ada Hill, Office Manager: ada@orchard.test</p><p>Eva Reed, Owner: eva@orchard.test</p>"""
    for service, first in [("pest control", "Ada Hill"), ("IT support", "Ada Hill"), ("SEO", "Eva Reed")]:
        found = review([parse(ROOT, html)], "Orchard", service)["contacts"]
        assert found[0]["name"] == first, service


def test_grounds_manager_first_for_landscaping():
    html = """<p>Ana Cole, Owner: ana@orchard.test</p><p>Ben Ruiz, Grounds Manager: ben@orchard.test</p>"""
    found = review([parse(ROOT, html)], "Orchard", "landscaping")["contacts"]
    assert found[0]["name"] == "Ben Ruiz" and found[0]["reason"] == "Role related to your service"


def test_free_mailbox_must_be_the_brand_itself():
    found = emails("<p>Review by Sam: write to wrenandmossfan@gmail.com for gossip</p>",
                   url="https://wrenandmoss.test/", organization="Wren and Moss")
    assert found == []
    assert emails("<p>wrenandmosspdx@gmail.com</p>", url="https://wrenandmoss.test/",
                  organization="Wren and Moss") == [("wrenandmosspdx@gmail.com", "Page text", True)]


def test_a_hostile_script_cannot_stall_the_page_data_scan():
    """Review (2026-12-19): an unbounded key pattern backtracked quadratically (about 100 s for one 400 KB script)."""
    import time
    from gambit.outreach.htmlparse import DATA_EMAIL_RE
    started = time.monotonic()
    assert not list(DATA_EMAIL_RE.finditer('"' + "mail" * 100_000))
    assert time.monotonic() - started < 1.0
