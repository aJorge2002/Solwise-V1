"""Outreach evaluation harness (2026-12-08). Runs the real outreach pipeline (``runs.execute``) for fixed cases.

Run it inside the app container, against a pinned copy of the code, with a THROWAWAY data folder:

    PYTHONPATH=<code>/src python eval_runs.py <data_dir> <tag> [case ...]

It uses the server's own provider settings (Claude, Places, geocoder) but its own ledger, outreach store and research
cache under <data_dir>, so nothing in /data/Gambit is read or written. Each run is capped by
GAMBIT_OUTREACH_RUN_MAX_USD (set to 2.00 here). It prints one JSON line per run: outcome, timings, cost from the ledger,
and per-lead quality signals (kept brief facts with their sources, reachability, fit). Business names are public; no
user data is involved. Nothing is sent: drafts stay "proposed"."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

DATA, TAG = Path(sys.argv[1]), sys.argv[2]
DATA.mkdir(parents=True, exist_ok=True)
os.environ["GAMBIT_OUTREACH_RUN_MAX_USD"] = "2.00"

from gambit.discovery import geocoding  # noqa: E402
from gambit.insights.ledger import AiLedger, limits_from_env  # noqa: E402
from gambit.outreach import runs, sources  # noqa: E402
from gambit.outreach.area import RunArea  # noqa: E402
from gambit.outreach.buyers import RunInputs  # noqa: E402
from gambit.outreach.claude_client import ClaudeClient  # noqa: E402
from gambit.outreach.config import OutreachConfig  # noqa: E402
from gambit.outreach.places import PlacesClient  # noqa: E402
from gambit.outreach.store import OutreachStore  # noqa: E402

try:
    from gambit.outreach.cache import ResearchCache  # noqa: E402
except ImportError:   # older code under test
    ResearchCache = None

CASES = {
    # representative: local digital service to local trades
    "web_trades_slo": {"service": "Website design and local SEO", "where": "San Luis Obispo, CA", "buyer_kind": "trades",
                       "extra_words": "", "next_step": "a short call", "count": "5"},
    # representative: different offer and buyer kind
    "receptionist_dental_fresno": {"service": "AI receptionist that answers missed calls", "where": "Fresno, CA",
                                   "buyer_kind": "medical_offices", "extra_words": "", "next_step": "a 15 minute demo",
                                   "count": "5"},
    # hard: no area, buyers described in words
    "anywhere_startups": {"service": "Bookkeeping and fractional CFO services", "where": "Anywhere", "buyer_kind": "other",
                          "extra_words": "seed-stage SaaS startups", "next_step": "a short call", "count": "3"},
    # malformed inputs (no cost: refused before any call)
    "malformed_no_place": {"service": "Website design", "where": "", "buyer_kind": "trades", "extra_words": "",
                           "next_step": "a short call", "count": "5"},
    "malformed_bad_zip": {"service": "Website design", "where": "9340", "buyer_kind": "trades", "extra_words": "",
                          "next_step": "a short call", "count": "5"},
}
SENDER = dict(business_name="Eval Studio", sender_name="Alex Evaluator", postal_address="100 Main Street, San Luis Obispo, CA 93401",
              reply_to="", alternatives={}, facts=[{"id": "S1", "text": "We build websites and run local SEO for small "
                                                                        "service businesses.", "approved": True}])

env = dict(os.environ)
cfg = OutreachConfig.from_env(env)
claude = ClaudeClient(cfg.openai)
store = OutreachStore(DATA / "outreach.db")
ledger = AiLedger(DATA / "ai_usage.db")
geocoder = geocoding.Geocoder(enabled=geocoding.geocoder_enabled(env), endpoint=geocoding.endpoint_from(env),
                              cache_dir=DATA / "geocode")
cache = ResearchCache(DATA / "outreach_cache.db") if ResearchCache is not None else None
owner = f"eval-{TAG}"
store.save_sender(owner, **SENDER)


def deps() -> runs.RunDeps:
    kw = dict(config=cfg, ledger=ledger, limits=limits_from_env(env),
              candidates=lambda i: sources.osm_candidates(i, geocoder=geocoder, radius=sources.PRO_RADIUS_MILES),
              fetcher_factory=sources.live_fetcher(), writer=claude, searcher=claude, researcher=claude,
              area_factory=(lambda i: RunArea(i, geocoder)) if geocoder.enabled else None,
              places=PlacesClient.from_env(env, store), assessor=claude, detailer=claude, source_label="OpenStreetMap")
    if "cache" in runs.RunDeps.__dataclass_fields__:
        kw["cache"] = cache
    return runs.RunDeps(**kw)


for name in sys.argv[3:]:
    case = CASES[name]
    row = {"tag": TAG, "case": name}
    try:
        inputs = RunInputs.parse(case)
    except ValueError as error:
        row.update(outcome="refused", message=str(error))
        print(json.dumps(row), flush=True)
        continue
    spent_before = ledger.usage_for(owner).spent_total_micro
    run_id = store.create_run(owner, inputs)
    t = time.perf_counter()
    runs.execute(owner, run_id, store=store, deps=deps())
    secs = time.perf_counter() - t
    r = store.run(owner, run_id)
    prospects = store.prospects(owner, run_id)
    drafts = {d["organization"]: d for d in store.drafts(owner, run_id)}
    leads = []
    for p in prospects:
        det = p.get("details") or {}
        brief = det.get("brief") or {}
        facts = {k: brief.get(k) for k in ("what", "since", "owner", "hours", "email") if brief.get(k)}
        lists = {k: len(brief.get(k) or []) for k in ("ratings", "signals", "phones", "addresses") if brief.get(k)}
        sourced = all((v or {}).get("source_url") for v in facts.values()) and all(
            all(x.get("source_url") for x in brief.get(k) or []) for k in lists)
        d = drafts.get(p["organization"])
        leads.append({"org": p["organization"], "decision": p["decision"], "reason": p["reason"][:120],
                      "fit": p.get("fit_score"), "lead": bool(det.get("lead")), "email": bool(p.get("contact_email")),
                      "phone": bool(det.get("phones")), "has_site": bool(p.get("website")),
                      "facts": len(facts) + sum(lists.values()), "all_sourced": sourced,
                      "draft": bool(d), "draft_words": len(str((d or {}).get("body") or "").split())})
    row.update(outcome=r["status"], message=r["message"][:200], secs=round(secs, 1),
               cost_usd=round((ledger.usage_for(owner).spent_total_micro - spent_before) / 1e6, 3),
               found=r["found"], qualified=r["qualified"], held=r["held"], skipped=r["skipped"], drafted=r["drafted"],
               leads=sum(1 for x in leads if x["lead"]), prospects=leads)
    print(json.dumps(row), flush=True)
