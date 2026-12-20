"""Replay a private website snapshot locally. Outputs aggregate counts only, with no network access."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.outreach.contacts import review
from gambit.outreach.htmlparse import parse
from gambit.outreach.sources import domain_of

SAMPLE_SHA = "7231575a664d75a9bc33f4b6ec6e3822efcdee23477dedcb9e3befd621457de2"


def metrics(result):
    rows = result["contacts"]
    return Counter(email=int(any(r["email"] for r in rows)), role=int(any(r["name"] for r in rows)),
                   paired=int(any(r["name"] and r["email"] for r in rows)), phone=int(bool(result.get("phone"))),
                   form=int(bool(result.get("form"))), restricted=int(result["restricted"]),
                   any_channel=int(bool(result.get("phone") or result.get("form") or any(r["email"] for r in rows))),
                   unreadable=int(bool(result.get("unreadable"))),
                   addresses=sum(bool(r["email"]) for r in rows))


def replay(root, output):
    raw = (root / "sample.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SAMPLE_SHA:
        raise ValueError("This is not the frozen 300-business sample")
    sample = json.loads(raw)
    groups = defaultdict(Counter)
    statuses = Counter()
    totals = defaultdict(Counter)
    times = []
    retry_times = []
    audit = Counter()
    for entry in sample:
        category = groups[entry["category"]]
        category["businesses"] += 1
        category["listed_sites"] += bool(entry["url"])
        filename = entry["id"] + ".json.gz"
        first = json.loads(gzip.decompress((root / filename).read_bytes()))
        statuses[first["status"]] += 1
        if entry["url"] and first["status"] != "platform":
            times.append(first["seconds"])
        audit["initial_requests"] += first["requests"]
        audit["initial_pages"] += len(first["pages"])
        record = first
        if first["status"] == "too_large":
            record = json.loads(gzip.decompress((root / ("large-" + filename)).read_bytes()))
            retry_times.append(record["seconds"])
            audit["retry_requests"] += record["requests"]
            audit["retry_pages"] += len(record["pages"])
        if record["status"] != "ok":
            continue
        pages = [parse(url, html) for url, html in record["pages"]]
        updated = review(pages, entry["name"], "commercial cleaning")
        current = metrics(updated)
        if first["status"] == "ok":
            category["initial_read"] += 1
            old = metrics(first["result"])
            totals["before"].update(old)
            totals["same_pages"].update(current)
            for key in ("email", "role"):
                category["before_" + key] += old[key]
                category["same_pages_" + key] += current[key]
                if old[key] and not current[key]:
                    audit["lost_" + key] += 1
        category["read"] += 1
        category.update(current)
        totals["expanded"].update(current)
        sources = {p.url for p in pages}
        for row in updated["contacts"]:
            if row["url"] not in sources:
                raise ValueError("Missing source page")
            email = row["email"]
            if email:
                audit["address_" + row["method"]] += 1
                if row.get("other_domain"):
                    audit["different_domain_addresses"] += 1
        if current["email"] and all(r.get("other_domain") for r in updated["contacts"] if r["email"]):
            audit["only_other_domains"] += 1
        audit["partial"] += bool(record["result"].get("partial"))
        audit["no_email_with_role"] += int(current["role"] and not current["email"])
        audit["email_with_role"] += int(current["role"] and current["email"])
        audit["no_email_with_channel"] += int(current["any_channel"] and not current["email"])
        audit["email_with_role_fit"] += int(current["email"] and any(
            row["reason"] in {"Role related to your service", "Office operations", "Business leadership"}
            for row in updated["contacts"] if row["name"]))
        if any(domain_of(p.url) != domain_of(entry["url"]) for p in pages):
            audit["changed_host"] += 1
    keys = ("businesses", "listed_sites", "initial_read", "before_email", "before_role", "same_pages_email",
            "same_pages_role", "read", "email", "role", "paired", "phone", "form", "any_channel", "restricted", "unreadable", "addresses")
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("category", *keys))
        for label, group in sorted(groups.items()):
            writer.writerow((label, *(group[k] for k in keys)))
        writer.writerow(("Total", *(sum(group[k] for group in groups.values()) for k in keys)))
    print(statuses)
    for stage, counts in totals.items():
        print(stage, counts)
    print(audit)
    for label, seconds in (("first", times), ("retry", retry_times)):
        print(label, len(seconds), "median", statistics.median(seconds), "p95", sorted(seconds)[int(.95 * len(seconds))])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    replay(args.snapshot, args.csv)
