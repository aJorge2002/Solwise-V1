#!/bin/sh
# Encrypt the newest verified backup into /offsite. The compose mount must point at
# storage independent of this server before this script is scheduled.
set -eu

compose=/opt/solwise/deploy/compose.yml
latest=$(find /srv/solwise/data/backups -maxdepth 1 -type f -name 'solwise-backup-*.tar.gz' -print | sort | tail -n 1)
if [ -z "$latest" ]; then
  echo "error: no Solwise backup found" >&2
  exit 1
fi

name=$(basename "$latest")
docker compose -f "$compose" exec -T app python -m gambit.backup verify "/data/backups/$name"
docker compose -f "$compose" exec -T app python -m gambit.backup encrypt "/data/backups/$name" --out "/offsite/$name.enc"
docker compose -f "$compose" exec -T app python -m gambit.backup verify-encrypted "/offsite/$name.enc"
