"""Offline capability comparison on invented sites, not an estimate of real-world coverage.

Run with python scripts/benchmark_contacts.py. Each case has one expected business inbox
or none. Compare the existing search's selected email with review of the same pages
and with deeper review on eligible misses. Count distinct sites, never raw addresses.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.outreach.buyers import RunInputs
from gambit.outreach.contacts import discover, review
from gambit.outreach.qualify import qualify
from gambit.outreach.sources import collect_pages
from gambit.research.safe_fetch import FetchBlocked, FetchedPage

ROOT = "https://cedar.test/"
CASES = [
    ("plain", "hello", {"": "Contact hello@cedar.test today."}),
    ("link", "office", {"": '<a href="mailto:office@cedar.test?subject=Hello">Email us</a>'}),
    ("entity", "main", {"": 'main&#64;cedar.test'}),
    ("owner", "uma", {"": "<p>Uma Lee, Owner: uma@cedar.test</p>"}),
    ("about", "team", {"": '<a href="/about">About</a>', "about": "team@cedar.test"}),
    ("staff", "rob", {"": '<a href="/staff">Our staff</a>', "staff": "Rob Lane, Director: rob@cedar.test"}),
    ("official mailbox", "cedaroffice@gmail.com", {"": '<a href="mailto:cedaroffice@gmail.com">Office</a>'}),
    ("vendor", "procurement", {"": '<a href="/vendors">Vendors</a>', "vendors": "procurement@cedar.test"}),
    ("subdomain", "info@east.cedar.test", {"": "info@east.cedar.test"}),
    ("written out", "office", {"": "office [at] cedar [dot] test"}),
    ("company metadata", "office", {"": '<script type="application/ld+json">'
                                      '{"@type":"LocalBusiness","email":"office@cedar.test"}</script>'}),
    ("person metadata", "mo", {"": '<script type="application/ld+json">'
                                '{"@type":"Person","name":"Mo Reed","jobTitle":"CEO","email":"mo@cedar.test"}</script>'}),
    ("leadership", "liz", {"": '<a href="/leadership">Leadership</a>', "leadership": "Liz Day, Partner: liz@cedar.test"}),
    ("nested page", "finance", {"": '<a href="/contact">Contact</a>',
                                "contact": '<a href="/directory">Directory</a>', "directory": "finance@cedar.test"}),
    ("late contact", "main", {"": '<a href="/about">About</a><a href="/locations">Locations</a>'
                              '<a href="/contact">Contact</a>', "about": "History", "locations": "Fresno",
                              "contact": "main@cedar.test"}),
    ("split address", "desk", {"": "desk <span>@</span> cedar.test"}),
    ("newsletter", "", {"": '<form><input type="email"></form>'}),
    ("form only", "", {"": '<form><textarea name="message"></textarea></form>'}),
    ("phone only", "", {"": '<a href="tel:+15595550111">Call</a>'}),
    ("site credit", "", {"": "Site by design@studio.test"}),
    ("opt out", "", {"": "We do not accept proposals by email. info@cedar.test"}),
    ("jobs only", "", {"": "jobs@cedar.test"}),
    ("blocked", "", {"": '<a href="/contact">Contact</a>'}),
    ("script", "", {"": "<script>var example='unused@cedar.test'</script>"}),
]


class FictionalSite:
    def __init__(self, pages):
        self.pages = pages
        self.attempts = 0

    def same_site(self, url):
        return url.startswith(ROOT)

    def fetch_page(self, url):
        self.attempts += 1
        if not self.same_site(url) or url[len(ROOT):] not in self.pages:
            raise FetchBlocked("missing", "Fictional page missing")
        return FetchedPage(url=url, html="<p>Fresno, CA 93721</p>" + self.pages[url[len(ROOT):]])


def main():
    inputs = RunInputs("cleaning", ("Fresno",), (), "property_managers", (), "Call", 1)
    print("Case                     Search   Same     Deeper")
    hits = [0, 0, 0]
    wrong = [0, 0, 0]
    requests = [0, 0]
    for label, local, pages in CASES:
        expected = local if "@" in local or not local else local + "@cedar.test"
        site = FictionalSite(pages)
        pages_read = collect_pages(site, ROOT)
        old = qualify("Cedar", "cedar.test", pages_read, inputs, "2026-01-01")
        requests[0] += site.attempts
        selected = {old.contact_email} if old.contact_email else set()
        same = set(selected)
        eligible = old.decision != "skipped" and not old.no_email
        if not selected and eligible:
            same.update(r["email"] for r in review(pages_read, "Cedar", inputs.service)["contacts"] if r["email"])
        deeper = set(same)
        if not same and eligible:
            site = FictionalSite(pages)
            result = discover(site, ROOT, "Cedar", inputs.service)
            requests[1] += site.attempts
            deeper.update(r["email"] for r in result["contacts"] if r["email"])
        flags = []
        for i, addresses in enumerate([selected, same, deeper]):
            hits[i] += int(expected in addresses)
            wrong[i] += len(addresses - {expected})
            flags.append("wrong" if addresses - {expected} else "hit" if addresses else "miss" if expected else "-")
        print(f"{label:24} " + " ".join(f"{flag:8}" for flag in flags))
    print(f"{len(CASES)} sites, {sum(bool(c[1]) for c in CASES)} with an expected email")
    print("Correct sites:", hits, "Unexpected addresses:", wrong)
    print("Page attempts (search, extra):", requests)


if __name__ == "__main__":
    main()
