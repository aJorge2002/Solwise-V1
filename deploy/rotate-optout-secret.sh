#!/bin/bash
# Rotates the secret that signs unsubscribe and lead audit links (GAMBIT_OUTREACH_OPTOUT_SECRET), then restarts Solwise
# and checks the links. No secret is ever shown on screen or written anywhere but the settings file.
#
#   sudo bash /opt/solwise/deploy/rotate-optout-secret.sh           rotate: new secret, the old one kept as "previous"
#   sudo bash /opt/solwise/deploy/rotate-optout-secret.sh --check   only check the links (changes nothing)
#   sudo bash /opt/solwise/deploy/rotate-optout-secret.sh --retire  drop the previous secrets (at least 30 days later)
#
# After a rotation, new links are signed with the new secret. Unsubscribe links in emails already sent still work, but
# only for addresses the business really emailed (the old secret cannot unsubscribe anyone else). Lead audit links signed
# with the old secret stop working at once: they show research about a lead, so the old secret must not open them.
# Needs the code from 2026-12-13 (GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS); deploy that first.
set -euo pipefail
ENV=/opt/solwise/deploy/.env
CUR=GAMBIT_OUTREACH_OPTOUT_SECRET
PREV=GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS
cd /opt/solwise/deploy

check() {
  # Inside the app container: sign test links and open them on the app itself (GET only, which changes nothing).
  docker compose exec -T app python - <<'PY'
import os, sqlite3, urllib.error, urllib.request
from gambit.outreach.optout import make_audit_token, make_token
from gambit.outreach.store import OutreachStore

cur = os.environ.get("GAMBIT_OUTREACH_OPTOUT_SECRET", "")
prev = [s for s in os.environ.get("GAMBIT_OUTREACH_OPTOUT_SECRET_PREVIOUS", "").split(",") if s.strip()]

def status(path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:5000{path}", timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code

ok = True
def expect(label, got, want):
    global ok
    ok = ok and got == want
    print(f"{'ok  ' if got == want else 'FAIL'} {label}: {got} (expected {want})")

if not cur:
    print("FAIL no current secret is set"); raise SystemExit(1)
expect("a new unsubscribe link opens", status("/u/" + make_token("rotation-check", "check@invalid.example", cur)), 200)
for n, old in enumerate(prev, 1):
    expect(f"an old link (previous secret {n}) for an address never emailed is refused",
           status("/u/" + make_token("rotation-check", "check@invalid.example", old)), 404)
    db = sqlite3.connect(f"file:{OutreachStore().path}?mode=ro", uri=True)
    row = db.execute("SELECT owner_id, recipient FROM sends WHERE status = 'sent' ORDER BY rowid DESC LIMIT 1").fetchone()
    if row:
        expect(f"an old link (previous secret {n}) for an address really emailed opens", status("/u/" + make_token(row[0], row[1], old)), 200)
        expect(f"an old lead audit link (previous secret {n}) is refused", status("/a/" + make_audit_token(row[0], 1, old)), 404)
    else:
        print(f"skip no email has been sent yet, so an old link for an emailed address cannot be tried")
print("all checks passed" if ok else "SOME CHECKS FAILED")
raise SystemExit(0 if ok else 1)
PY
}

restart() {
  docker compose up -d >/dev/null 2>&1
  for _ in $(seq 1 30); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' deploy-app-1 2>/dev/null)" = healthy ] && return 0
    sleep 2
  done
  echo "Solwise did not report healthy within a minute. The settings before this change are in $1"; exit 1
}

case "${1:-}" in
  --check) check; exit $? ;;
  --retire)
    grep -q "^$PREV=." "$ENV" || { echo "No previous secret is set. Nothing changed."; exit 0; }
    backup="$ENV.before-optout-retire-$(date -u +%Y%m%dT%H%M%SZ)"; cp "$ENV" "$backup"; chmod 600 "$backup"
    sed -i "s|^$PREV=.*|$PREV=|" "$ENV"
    restart "$backup"; echo "Previous secrets removed, and Solwise restarted. Old unsubscribe links now show how to reply instead."
    check; exit $? ;;
  "") ;;
  *) echo "Unknown option: $1"; exit 2 ;;
esac

grep -q "^$CUR=." "$ENV" || { echo "No unsubscribe secret is set yet. Nothing changed."; exit 1; }
backup="$ENV.before-optout-rotation-$(date -u +%Y%m%dT%H%M%SZ)"
cp "$ENV" "$backup"; chmod 600 "$backup"
# The values travel only through environment variables of this script, never arguments or the screen.
NEW_SECRET=$(openssl rand -hex 32) ENVFILE="$ENV" CUR="$CUR" PREV="$PREV" python3 - <<'PY'
import os
path, cur, prev, new = os.environ["ENVFILE"], os.environ["CUR"], os.environ["PREV"], os.environ["NEW_SECRET"]
lines = open(path, encoding="utf-8").read().splitlines()
old = next(l.split("=", 1)[1] for l in lines if l.startswith(cur + "="))
earlier = next((l.split("=", 1)[1] for l in lines if l.startswith(prev + "=")), "")
keep = ",".join(dict.fromkeys(s for s in [old, *earlier.split(",")] if s.strip() and s != new))
out = [l for l in lines if not l.startswith(prev + "=")]
out = [f"{cur}={new}" if l.startswith(cur + "=") else l for l in out] + [f"{prev}={keep}"]
open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
PY
chmod 600 "$ENV"
restart "$backup"
echo "New secret saved, and Solwise restarted. The settings before this change are in $backup (readable by root only)."
check
echo "In 90 days (at least 30), run this script with --retire to drop the old secret."
