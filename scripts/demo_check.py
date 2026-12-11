"""Is solwise.org ready to show? (2026-12-11, owner: "scripts for repetitive actions"). Run it right before a demo.

Checks the public site from this computer (health, home, sign in, pricing, free report, help) with timings, and with
--server also the container's health, error lines in the last hour, and today's AI spend from the ledger.
Reads only; changes nothing.

Run:  python scripts/demo_check.py            (public pages only)
      python scripts/demo_check.py --server   (also the server; needs the SSH key, like scripts/release.py)
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

SITE = "https://solwise.org"
PAGES = ("/healthz", "/", "/login", "/signup", "/pricing", "/report/new", "/help")   # /report redirects to /report/new
KEY = os.environ.get("SOLWISE_SSH_KEY") or str(Path.home() / ".ssh" / "lightsail-oregon.pem")
SERVER = os.environ.get("SOLWISE_SERVER") or "ubuntu@35.92.67.206"
SLOW = 3.0   # seconds


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # report a redirect instead of following it
        return None


def check(path: str) -> tuple[str, float]:
    opener = urllib.request.build_opener(_NoRedirect)
    start = time.time()
    try:
        with opener.open(urllib.request.Request(SITE + path, headers={"User-Agent": "solwise-demo-check"}), timeout=20) as r:
            code = str(r.status)
    except urllib.error.HTTPError as error:
        code = str(error.code)
    except Exception as error:  # noqa: BLE001 - shown in the table
        code = type(error).__name__
    return code, time.time() - start


def server() -> list[str]:
    ledger = ("import sqlite3,os,datetime;d=os.path.join(os.environ.get('LOCALAPPDATA','/data'),'Gambit');"
              "p=os.path.join(d,'ai_usage.db');t=datetime.date.today().isoformat();"
              "c=sqlite3.connect(p);cols=[r[1] for r in c.execute('PRAGMA table_info(ai_usage)')];"
              "col='cost_micro' if 'cost_micro' in cols else None;"
              "print(round((c.execute(f'SELECT COALESCE(SUM({col}),0) FROM ai_usage WHERE created_at LIKE ?',(t+'%',))"
              ".fetchone()[0] if col else 0)/1e6,2))")
    script = ('echo "container: $(sudo docker inspect -f "{{.State.Health.Status}}" deploy-app-1)"; '
              'cd /opt/solwise/deploy; echo "error lines, last hour: $(sudo docker compose logs --since 60m app 2>&1 | '
              'grep -ciE "error|traceback|exception")"; echo "deployed: $(cat /opt/solwise/DEPLOYED 2>/dev/null || echo unknown)"; '
              f'echo "AI spend today (USD, ledger): $(sudo docker compose exec -T app python -c {shlex.quote(ledger)} 2>/dev/null || echo n/a)"')
    done = subprocess.run(["ssh", "-i", KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", SERVER, script],
                          capture_output=True, text=True, timeout=120)
    return (done.stdout or done.stderr).strip().splitlines()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--server", action="store_true", help="also check the server over SSH")
    args = ap.parse_args(argv)
    bad = 0
    print(f"{SITE}")
    for path in PAGES:
        code, seconds = check(path)
        flag = "" if code == "200" and seconds < SLOW else ("  << slow" if code == "200" else "  << PROBLEM")
        bad += code != "200"
        print(f"  {code:>4}  {seconds:5.2f}s  {path}{flag}")
    if args.server:
        print("server")
        for line in server():
            print(f"  {line}")
    print("Ready." if not bad else f"{bad} page(s) did not answer 200: use the saved tab and screenshots.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
