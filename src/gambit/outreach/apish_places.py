"""Optional API.SH Maps supplement. Only a public buyer category and locality leave the server."""
import http.client
import json
import sqlite3
from contextlib import closing
from urllib.parse import urlencode, urlsplit

from gambit.outreach.sources import Candidate


def lookup(key, query):
    connection = http.client.HTTPSConnection("api.api.sh", timeout=8)
    try:
        connection.request("GET", "/google-maps/v1/search?" + urlencode({"q": query}),
                           headers={"x-api-key": key})
        response = connection.getresponse()
        if response.status != 200:
            return []
        rows = json.loads(response.read(2_000_000)).get("places") or []
        result = []
        for row in rows[:20]:
            site, name = row.get("website"), row.get("name")
            if not isinstance(site, str) or not isinstance(name, str) or row.get("permanently_closed"):
                continue
            url = urlsplit(site)
            if url.scheme in ("https", "http") and url.hostname and name.strip() and not url.username:
                result.append(Candidate(name.strip()[:200], site, "apish"))
        return result
    finally:
        connection.close()


def supplement(inputs, count, key, path):
    # One request per short search. A shared monthly ceiling also bounds concurrent workers.
    if (not key or count >= inputs.count or inputs.anywhere or inputs.nationwide
            or inputs.buyer_kind == "other" or not inputs.research_budget):
        return []
    places = inputs.cities + inputs.zips
    query = _query(inputs, places)
    if not query:
        return []
    with closing(sqlite3.connect(path, timeout=2)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS quota (month TEXT PRIMARY KEY, calls INTEGER)")
        db.execute("INSERT OR IGNORE INTO quota VALUES (strftime('%Y-%m','now'),0)")
        used = db.execute("UPDATE quota SET calls=calls+1 WHERE month=strftime('%Y-%m','now') AND calls<500")
        db.commit()
        if not used.rowcount:
            return []
    blocked = [o.lower() for o in inputs.exclude_orgs or () if o.strip()]
    return [c for c in lookup(key, query) if not any(o in c.name.lower() for o in blocked)]


def _query(inputs, places):
    """2026-12-21: business profile searches too. A profile plan names its own categories per place; the first place
    that has one is searched (still one request), labelled from the public vocabulary only."""
    if not inputs.plan:
        return f"{inputs.kind.label} in {places[0]}" if places else ""
    from gambit.outreach.buyer_recommend import category_label
    for place in places or [where for where, _, _ in inputs.plan]:
        keys, terms = inputs.plan_for(place)
        if keys or terms:
            what = category_label(keys[0]) if keys else terms[0]
            return f"{what} in {place}"
    return ""
