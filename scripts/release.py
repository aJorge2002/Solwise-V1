"""Release a commit of main to solwise.org in one command (2026-12-11, owner: "scripts for repetitive actions").

The same steps as every deploy in docs/brain/03 Status.md, stopping at the first problem:
  1. the commit is on origin/main (fetched first)
  2. the full suite passes (scripts/run_tests.py; --skip-tests only when it already passed on this exact commit)
  3. a server backup (gambit.backup create --keep 14)
  4. git archive -> copy -> unpack in /opt/solwise -> docker compose up -d --build
  5. checks: container healthy, /healthz, public pages 200, signed-in pages 302, no error lines, crm.db version
  6. prints the backup name and the rollback line, and records the commit in /opt/solwise/DEPLOYED

Run (PowerShell or bash), from the Solwise folder:
  python scripts/release.py                 # deploys origin/main after the suite passes; asks to type "deploy"
  python scripts/release.py --commit 8030b4f --skip-tests --yes
Settings: SOLWISE_SSH_KEY (default ~/.ssh/lightsail-oregon.pem), SOLWISE_SERVER (default ubuntu@35.92.67.206).
Standard library only. It never pushes, merges or changes the server's settings."""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = os.environ.get("SOLWISE_SSH_KEY") or str(Path.home() / ".ssh" / "lightsail-oregon.pem")
SERVER = os.environ.get("SOLWISE_SERVER") or "ubuntu@35.92.67.206"
PUBLIC = ("/", "/login", "/signup", "/pricing", "/about")
SIGNED_IN = ("/agency", "/app", "/work/outreach")
SITE = "https://solwise.org"


class Stop(Exception):
    pass


def say(text: str) -> None:
    print(text, flush=True)


def run(cmd: list[str], *, cwd: Path = ROOT, check: bool = True, timeout: int = 900) -> str:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if check and done.returncode != 0:
        raise Stop(f"{' '.join(cmd[:3])} failed:\n{(done.stdout + done.stderr).strip()[-1500:]}")
    return done.stdout.strip()


def ssh(script: str, timeout: int = 900) -> str:
    return run(["ssh", "-i", KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", SERVER, script], timeout=timeout)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit", default="origin/main", help="what to deploy (default origin/main)")
    ap.add_argument("--skip-tests", action="store_true", help="only when the full suite already passed on this commit")
    ap.add_argument("--yes", action="store_true", help="do not ask to type 'deploy'")
    args = ap.parse_args(argv)
    try:
        say("1/6 Checking the commit...")
        run(["git", "fetch", "-q", "origin"])
        sha = run(["git", "rev-parse", "--short", f"{args.commit}^{{commit}}"])
        if subprocess.run(["git", "merge-base", "--is-ancestor", sha, "origin/main"], cwd=ROOT).returncode != 0:
            raise Stop(f"{sha} is not on origin/main. Merge its pull request first.")
        title = run(["git", "log", "-1", "--format=%s", sha])
        previous = ssh("cat /opt/solwise/DEPLOYED 2>/dev/null || echo unknown").split()[0]
        say(f"    deploying {sha} ({title}); live now: {previous}")
        if not args.yes and input('    Type "deploy" to continue: ').strip().lower() != "deploy":
            raise Stop("Stopped: nothing was changed.")

        if args.skip_tests:
            say("2/6 Tests skipped (--skip-tests).")
        else:
            say("2/6 Running the full suite on that commit (about 6 to 9 minutes)...")
            with tempfile.TemporaryDirectory() as tmp:
                run(["git", "worktree", "add", "-q", "--detach", tmp, sha])
                try:
                    out = run([sys.executable, "scripts/run_tests.py"], cwd=Path(tmp), check=False, timeout=3600)
                finally:
                    run(["git", "worktree", "remove", "--force", tmp], check=False)
            total = next((ln for ln in out.splitlines() if ln.startswith("total:")), out[-400:])
            say(f"    {total}")
            if " 0 failed" not in total or " 0 errors" not in total:
                raise Stop("The suite did not pass. Nothing was deployed.")

        say("3/6 Backing up the server...")
        backup = ssh("cd /opt/solwise/deploy && sudo docker compose exec -T app python -m gambit.backup create --keep 14 "
                     ">/dev/null && ls -t /srv/solwise/data/backups | head -1")
        if not backup.startswith("solwise-backup-"):
            raise Stop(f"No backup was made ({backup!r}). Nothing was deployed.")
        say(f"    {backup}")

        say("4/6 Copying the code and rebuilding...")
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "solwise-code.tar.gz"
            run(["git", "archive", "--format=tar.gz", "-o", str(archive), sha])
            run(["scp", "-q", "-i", KEY, str(archive), f"{SERVER}:/tmp/solwise-code.tar.gz"])
        ssh("sudo tar -xzf /tmp/solwise-code.tar.gz -C /opt/solwise && rm /tmp/solwise-code.tar.gz && "
            "cd /opt/solwise/deploy && sudo docker compose up -d --build >/dev/null 2>&1 && "
            f"echo {shlex.quote(sha)} | sudo tee /opt/solwise/DEPLOYED >/dev/null", timeout=1200)
        started = time.time()

        say("5/6 Checking...")
        health = ssh('for i in $(seq 1 30); do s=$(sudo docker inspect -f "{{.State.Health.Status}}" deploy-app-1); '
                     '[ "$s" = healthy ] && break; sleep 5; done; echo $s')
        problems = [] if health == "healthy" else [f"container is {health}"]
        pages = ssh("; ".join(f'printf "%s {p}\\n" $(curl -s -o /dev/null -w "%{{http_code}}" http://127.0.0.1:5000{p})'
                              for p in ("/healthz", *PUBLIC, *SIGNED_IN)))
        for line in pages.splitlines():
            code, path = line.split(" ", 1)
            want = "302" if path in SIGNED_IN else "200"
            if code != want:
                problems.append(f"{path} answered {code}, expected {want}")
        minutes = max(1, int((time.time() - started) // 60) + 2)
        errors = ssh(f"cd /opt/solwise/deploy && sudo docker compose logs --since {minutes}m app 2>&1 | "
                     "grep -ciE 'error|traceback|exception' || true")
        if errors.strip() not in ("", "0"):
            problems.append(f"{errors.strip()} error lines in the log")
        version = ssh("cd /opt/solwise/deploy && sudo docker compose exec -T app python -c "
                      + shlex.quote("import sqlite3,os;p=os.path.join(os.environ.get('LOCALAPPDATA','/data'),'Gambit',"
                                    "'crm.db');print(sqlite3.connect(p).execute('PRAGMA user_version').fetchone()[0])"))
        try:
            ask = urllib.request.Request(SITE + "/healthz", headers={"User-Agent": "solwise-release-check"})  # Cloudflare blocks Python-urllib
            with urllib.request.urlopen(ask, timeout=15) as reply:
                public = reply.status
        except Exception as error:  # noqa: BLE001 - reported, not raised
            public = type(error).__name__
        if public != 200:
            problems.append(f"{SITE}/healthz answered {public}")
        say(f"    health {health}; pages: {', '.join(ln.split()[0] + ' ' + ln.split()[1] for ln in pages.splitlines())}")
        say(f"    log error lines {errors.strip() or 0}; crm.db v{version}; public healthz {public}")

        say("6/6 Done." if not problems else "6/6 Deployed, but check these now:")
        for p in problems:
            say(f"    !! {p}")
        say(f"    Backup: {backup}")
        back = previous if previous != "unknown" else "<the commit live before, from docs/brain/03 Status.md>"
        say(f"    Rollback: python scripts/release.py --commit {back} --skip-tests, then restore the backup "
            "(docs/deploy-lightsail.md, part 8). From now on /opt/solwise/DEPLOYED records each release.")
        say("    Add the RELEASED line to docs/brain/03 Status.md.")
        return 1 if problems else 0
    except Stop as stop:
        say(f"STOPPED: {stop}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
