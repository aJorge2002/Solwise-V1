"""Contact intelligence benchmark on the frozen 300-business Portland sample (2026-12-19).

Offline by default: replays the private website snapshots in the evaluation folder through the application's own
modules (website_index, website_match, contacts). ``--refresh`` reads public pages only for website candidates that have
no snapshot yet, through the safe site reader (robots.txt, public addresses, size and time limits), and saves them in
the results folder. Original snapshots are never written.

Raw rows (business names, addresses found) go to the results folder, which must be outside version control. The
console and ``summary.json`` hold aggregate counts only.

    python scripts/benchmark_contact_intelligence.py ..\\public-eval ..\\eval-results\\v1-website [--refresh]
"""
from __future__ import annotations

import argparse
import collections
import csv
import gzip
import hashlib
import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.discovery import website_index  # noqa: E402
from gambit.outreach import contacts  # noqa: E402
from gambit.outreach.htmlparse import parse  # noqa: E402
from gambit.outreach.website_match import Listing, assess, combine, from_redirect, host_of, verify  # noqa: E402

SAMPLE_SHA = "7231575a664d75a9bc33f4b6ec6e3822efcdee23477dedcb9e3befd621457de2"
SERVICE = "commercial cleaning"
# A listed website in one of these states can be replaced by a found one (the same set the first study used).
REPLACEABLE = {"missing", "off_site", "http_error", "dns_failed", "network_error", "platform"}
GENERAL = {"info", "hello", "contact", "contactus", "office", "admin", "mail", "inquiries", "enquiries", "frontdesk",
           "reception", "team", "hi", "general", "us", "help", "ask", "questions"}


def kind_of(row: dict) -> str:
    """The app's own kind (contacts.email_kind), named the way the report names it."""
    kind = row.get("kind") or contacts.email_kind(row["email"], row.get("name", ""))
    return {"named": "named_direct", "department": "departmental", "published": "personal_looking"}.get(kind, kind)


def snapshot(root: Path, name: str) -> dict | None:
    path = root / name
    return json.loads(gzip.decompress(path.read_bytes())) if path.is_file() else None


def original(root: Path, entry: dict) -> dict:
    first = snapshot(root, entry["id"] + ".json.gz")
    if first["status"] == "too_large":
        retry = snapshot(root, "large-" + entry["id"] + ".json.gz")
        if retry and retry["status"] == "ok":
            return {**retry, "seconds_first": first["seconds"], "requests_first": first["requests"]}
    return first


def capture(url: str, organization: str) -> dict:
    """One read-only refresh of a candidate website, in the shape of the original snapshots."""
    from gambit.research.safe_fetch import FetchBlocked, SiteFetcher

    class Capture:
        def __init__(self):
            self.reader = SiteFetcher(url)
            self.same_site = self.reader.same_site
            self.limit_total = self.reader.limit_total
            self.outreach_start = self._start
            self.pages = []

        def _start(self, u):
            got, large = self.reader.outreach_start(u)
            self.pages.append([got.url, got.html])
            return got, large

        def fetch_page(self, u):
            time.sleep(0.35)
            got = self.reader.fetch_page(u)
            self.pages.append([got.url, got.html])
            return got

    started = time.monotonic()
    out = {"status": "ok", "pages": [], "requests": 0}
    fetcher = None
    try:
        fetcher = Capture()
        contacts.discover(fetcher, url, organization, SERVICE)
    except FetchBlocked as error:
        out["status"] = error.code
    except Exception as error:  # a broken page must not stop the benchmark
        out["status"] = type(error).__name__
    if fetcher:
        out.update(pages=fetcher.pages, requests=fetcher.reader.requests_made)
    out["seconds"] = round(time.monotonic() - started, 3)
    return out


def redirect_target(url: str) -> dict:
    """One request to the listed website to learn where it forwards (the target itself is not requested here)."""
    from gambit.research.safe_fetch import FetchBlocked, SiteFetcher

    try:
        SiteFetcher(url).fetch_page(url)
        return {"status": "ok", "target": ""}
    except FetchBlocked as error:
        return {"status": error.code, "target": error.target}


def build_index(root: Path, out: Path) -> tuple[Path, dict]:
    target = out / "sites.sqlite"
    stats = {}
    if not target.exists():
        files = sorted(root.glob("ov-*.json"))
        started = time.monotonic()
        tracemalloc.start()

        def lines():
            for f in files:
                for record in json.loads(f.read_bytes()):
                    yield json.dumps(record)
        count = website_index.build(lines(), target, meta={"release": "benchmark extract (Portland box)"})
        stats = {"index_rows": count, "index_build_seconds": round(time.monotonic() - started, 2),
                 "index_build_peak_mb": round(tracemalloc.get_traced_memory()[1] / 2**20, 1)}
        tracemalloc.stop()
    stats["index_bytes"] = target.stat().st_size
    return target, stats


def pages_of(record: dict | None) -> list:
    if not record or record.get("status") != "ok":
        return []
    return [parse(u, h) for u, h in record["pages"]]


def run(root: Path, out: Path, refresh: bool) -> dict:
    raw = (root / "sample.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SAMPLE_SHA:
        raise SystemExit("This is not the frozen 300-business sample")
    sample = json.loads(raw)
    assert len(sample) == 300 and len({e["category"] for e in sample}) == 20
    osm = {e["type"] + str(e["id"]): e for e in json.loads((root / "osm.json").read_bytes())["elements"]}
    snaps = out.parent / "refresh-snapshots"   # shared by every results version; files are added, never replaced
    snaps.mkdir(parents=True, exist_ok=True)
    index, stats = build_index(root, out)
    earlier_candidates = json.loads((root / "candidates.json").read_bytes()) if (root / "candidates.json").is_file() else {}
    listed_hosts = collections.Counter(host_of(e["url"]) for e in sample if e["url"])
    rows, evidence = [], []
    lookup_ms = []
    for i, entry in enumerate(sample):
        element = osm[entry["id"]]
        listing = Listing.from_tags(element.get("tags") or {}, element.get("lat"), element.get("lon"))
        first = original(root, entry)
        status = first["status"]
        row = {"i": i, "category": entry["category"], "listed": bool(entry["url"]), "status": status,
               "seconds": first.get("seconds_first", first.get("seconds", 0)) if entry["url"] else None,
               "requests": first.get("requests", 0) + first.get("requests_first", 0)}
        pages = pages_of(first)
        row["retrieved"] = bool(first.get("pages"))
        row["readable"] = any(p.text.strip() for p in pages)
        finding = {"status": "not_needed"}
        if status in REPLACEABLE:
            started = time.perf_counter()
            places = website_index.nearby(index, phone=listing.phone, house=listing.house, postcode=listing.postcode,
                                          locality=listing.city, lat=listing.lat, lon=listing.lon)
            own = host_of(entry["url"])
            taken = {h for h in listed_hosts if h != own}
            finding = assess(listing, places, taken_hosts=taken, exclude_host=own)
            lookup_ms.append((time.perf_counter() - started) * 1000)
            if status == "off_site":
                hop = snaps / f"redirect-{entry['id']}.json"
                if not hop.is_file() and refresh:
                    hop.write_text(json.dumps(redirect_target(entry["url"])))
                if hop.is_file():
                    target = json.loads(hop.read_text()).get("target", "")
                    if target and host_of(target) not in taken:
                        finding = combine(from_redirect(listing, target), finding)
            if finding["status"] == "likely":
                name = f"site-{entry['id']}-{hashlib.sha256(finding['url'].encode()).hexdigest()[:12]}.json.gz"
                alt = snapshot(snaps, name)
                if alt is None:
                    earlier = earlier_candidates.get(str(i), {})   # the first study's snapshot, reused when it is this site
                    if earlier and host_of(earlier.get("url", "")) == finding["host"]:
                        alt = snapshot(root, earlier["id"] + ".json.gz")
                    elif refresh:
                        alt = capture(finding["url"], entry["name"])
                        (snaps / name).write_bytes(gzip.compress(json.dumps(alt).encode(), compresslevel=6))
                finding["fetched"] = alt["status"] if alt else "not_fetched"
                alt_pages = pages_of(alt)
                if alt:
                    row["requests"] += alt.get("requests", 0)
                if alt_pages:
                    finding = verify(finding, listing, alt_pages)
                    finding["fetched"] = alt["status"]
                    if finding["status"] in ("confirmed", "likely"):
                        row["alt_pages"] = alt_pages
        row["website"] = finding["status"]
        row["website_replacement"] = bool(entry["url"]) and finding["status"] in ("confirmed", "likely")
        use = pages
        row["contacts_from"] = "listed" if pages else ""
        if finding["status"] == "confirmed":
            use, row["contacts_from"] = row.pop("alt_pages"), "found_confirmed"
        result = contacts.review(use, entry["name"], SERVICE) if use else {"contacts": [], "restricted": False}
        review_only = None
        if finding["status"] == "likely" and row.get("alt_pages"):
            review_only = contacts.review(row.pop("alt_pages"), entry["name"], SERVICE)
        row.pop("alt_pages", None)
        found = [c for c in result["contacts"] if c["email"]]
        kinds = collections.Counter(kind_of(c) for c in found)
        row.update(
            email=bool(found), same_domain=any(not c.get("other_domain") for c in found),
            other_domain=any(c.get("other_domain") for c in found), general=kinds["general"] > 0,
            departmental=kinds["departmental"] > 0, personal_looking=kinds["personal_looking"] > 0,
            named_direct=kinds["named_direct"] > 0, role=any(c["name"] for c in result["contacts"]),
            phone=bool(result.get("phone")), form=bool(result.get("form")), restricted=bool(result.get("restricted")),
            addresses=len(found), emails=sorted(c["email"] for c in found),
            review_email=bool(review_only and any(c["email"] for c in review_only["contacts"])))
        row["any_channel"] = row["email"] or row["phone"] or row["form"]
        row["ledger"] = ledger(row, finding)
        rows.append(row)
        evidence.append({"i": i, "category": entry["category"], "website": finding,
                         "contacts": result["contacts"], "review_only": (review_only or {}).get("contacts", [])})
    duplicates = collections.Counter(e for r in rows for e in r["emails"])
    summary = summarise(rows, stats, lookup_ms, duplicates)
    write_outputs(out, rows, evidence, summary)
    return summary


def ledger(row: dict, finding: dict) -> str:
    """Why a business has no published email (one reason each, in order of what blocks first)."""
    if row["email"]:
        return "email_found"
    if row["restricted"]:
        return "site_restricts_contact"
    if row["contacts_from"]:
        if not row["readable"]:
            return "site_unreadable_or_script_only"
        return "site_read_no_email_published"
    if finding["status"] in ("likely",):
        return "website_found_needs_review"
    if finding["status"] in ("ambiguous", "rejected"):
        return f"website_candidate_{finding['status']}"
    if not row["listed"]:
        return "no_website_known"
    return "listed_site_" + row["status"]


def pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.1f}%)" if d else f"{n}/0"


def summarise(rows: list, stats: dict, lookup_ms: list, duplicates: collections.Counter) -> dict:
    n = len(rows)
    count = lambda k: sum(bool(r[k]) for r in rows)  # noqa: E731
    web = collections.Counter(r["website"] for r in rows)
    listed = [r for r in rows if r["listed"]]
    readable = [r for r in rows if r["contacts_from"] and r["readable"]]
    seconds = sorted(r["seconds"] for r in rows if r["seconds"] is not None and r["status"] != "platform")
    summary = {
        "businesses": n,
        "1_listed_websites": count("listed"),
        "2_found_websites_confirmed_or_likely": web["confirmed"] + web["likely"],
        "3_found_websites_confirmed": web["confirmed"],
        "website_status": dict(web),
        "replacement_websites": sum(r["website_replacement"] for r in rows),
        "4_listed_retrieved": sum(r["retrieved"] for r in listed),
        "5_contacts_read_from_readable_site": len(readable),
        **{f"{k}": count(k) for k in ("email", "same_domain", "other_domain", "general", "departmental",
                                       "personal_looking", "named_direct", "role", "phone", "form", "any_channel",
                                       "restricted", "review_email")},
        "addresses": sum(r["addresses"] for r in rows),
        "duplicate_addresses_across_businesses": sum(1 for v in duplicates.values() if v > 1),
        "median_seconds_listed_site": statistics.median(seconds),
        "p95_seconds_listed_site": seconds[int(0.95 * len(seconds))],
        "requests_per_business": round(sum(r["requests"] for r in rows) / n, 2),
        "index_lookup_ms_median": round(statistics.median(lookup_ms), 2) if lookup_ms else 0,
        "index_lookup_ms_max": round(max(lookup_ms), 2) if lookup_ms else 0,
        **stats,
        "ledger": dict(collections.Counter(r["ledger"] for r in rows).most_common()),
        "conditional_email": {"listed_websites": pct(sum(r["email"] for r in listed), len(listed)),
                              "readable_websites": pct(sum(r["email"] for r in readable), len(readable))},
    }
    return summary


def write_outputs(out: Path, rows: list, evidence: list, summary: dict) -> None:
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    (out / "evidence.json").write_text(json.dumps(evidence, indent=1, ensure_ascii=False), encoding="utf-8")
    keys = ["category", "n", "listed", "website_found", "readable", "email", "same_domain", "general", "role",
            "named_direct", "phone", "form", "any_channel"]
    groups = collections.defaultdict(collections.Counter)
    for r in rows:
        g = groups[r["category"]]
        g.update(n=1, listed=r["listed"], website_found=r["website"] in ("confirmed",), readable=bool(r["contacts_from"] and r["readable"]),
                 **{k: bool(r[k]) for k in keys[5:]})
    with (out / "categories.csv").open("w", newline="") as stream:
        w = csv.writer(stream, lineterminator="\n")
        w.writerow(keys)
        for name, g in sorted(groups.items()):
            w.writerow([name, *(g[k] for k in keys[1:])])
        w.writerow(["Total", *(sum(g[k] for g in groups.values()) for k in keys[1:])])
    with (out / "rows.csv").open("w", newline="") as stream:
        w = csv.writer(stream, lineterminator="\n")
        cols = [k for k in rows[0] if k != "emails"]
        w.writerow(cols)
        for r in rows:
            w.writerow([r[k] for k in cols])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("eval_dir", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--refresh", action="store_true", help="read new website candidates (public pages only)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = run(args.eval_dir, args.out, args.refresh)
    print(json.dumps(result, indent=1))
