"""Offline demo of the Outreach tab's engine (2026-11-21). No network, no credentials, fictional businesses only.

Runs one fictional sender through a run (fixture candidates and pages, the offline writer), accepts every proposed draft,
sends them to a local test outbox, and prints prospects with their evidence and the final emails.

    python scripts/outreach_demo.py            # writes under a new temporary folder
    python scripts/outreach_demo.py --out demo  # or under ./demo
"""

from __future__ import annotations

import argparse
import email
import email.policy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gambit.insights.ledger import AiLedger, Limits  # noqa: E402
from gambit.outreach import runs  # noqa: E402
from gambit.outreach.buyers import RunInputs  # noqa: E402
from gambit.outreach.config import OutreachConfig  # noqa: E402
from gambit.outreach.sending import LocalOutbox, send_accepted  # noqa: E402
from gambit.outreach.sources import fixture_candidates, fixture_fetcher  # noqa: E402
from gambit.outreach.store import OutreachStore  # noqa: E402

OWNER = "demo-owner"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="folder for the demo database and outbox (default: a new temporary folder)")
    args = parser.parse_args()
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(prefix="outreach-demo-"))
    out.mkdir(parents=True, exist_ok=True)

    config = OutreachConfig.from_env({"GAMBIT_OUTREACH_MODE": "demo", "GAMBIT_OUTREACH_OUTBOX_DIR": str(out / "outbox")})
    store = OutreachStore(out / "outreach.db")
    store.save_sender(OWNER, business_name="Clear View Windows", sender_name="Sam Lee",
                      postal_address="1 Main Street, Fresno, CA 93721", reply_to="",
                      facts=[{"id": "S1", "text": "We clean windows for 40 office buildings in the Central Valley.", "approved": True}],
                      alternatives={})
    limits = Limits(user_daily_micro=0, user_total_micro=0, user_credits=0, app_daily_micro=0, app_monthly_micro=0)
    deps = runs.RunDeps(config=config, ledger=AiLedger(out / "ai_usage.db"), limits=limits,
                        candidates=lambda i: fixture_candidates(config.fixtures_dir, i),
                        fetcher_factory=fixture_fetcher(config.fixtures_dir))
    inputs = RunInputs("commercial window cleaning", ("Fresno", "Clovis"), (), "property_managers", (),
                       "a short call next week", 10)
    run_id = store.create_run(OWNER, inputs)
    runs.execute(OWNER, run_id, store=store, deps=deps)
    run = store.run(OWNER, run_id)
    print(f"Run {run_id}: {run['status']}. Found {run['found']}, qualified {run['qualified']}, held {run['held']}, "
          f"skipped {run['skipped']}, drafted {run['drafted']}.\n")

    for p in store.prospects(OWNER, run_id):
        print(f"- {p['organization']} [{p['decision']}] {p['contact_email'] or 'no published email'}: {p['reason']}")
        for e in p["evidence"]:
            print(f"    {e['evidence_id']} {e['url']} ({e['retrieved_at'][:10]}): \"{e['excerpt']}\"")
    print()

    for d in store.drafts(OWNER, run_id):
        if d["status"] == "proposed":
            store.set_draft(OWNER, d["id"], status="accepted")
    summary = send_accepted(OWNER, run_id, store=store, adapter=LocalOutbox(config.outbox_dir, OWNER),
                            sender=store.sender(OWNER), inputs=inputs,
                            unsubscribe_url=lambda addr: "https://solwise.example/u/demo")
    print(f"Saved {summary.sent} to the test outbox ({summary.held} held, {summary.failed} failed).\n")
    for path in sorted((out / "outbox").rglob("*.eml")):
        msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        print(f"===== {path.name}\nTo: {msg['To']}\nSubject: {msg['Subject']}\nList-Unsubscribe: {msg['List-Unsubscribe']}\n")
        print(msg.get_content())
    print(f"Demo files are in {out}")


if __name__ == "__main__":
    main()
