#!/bin/sh
# 2026-11-28: nightly off-site copy. Encrypts and restore-checks the newest backup (export-backup.sh), uploads the
# encrypted file to the S3 bucket set by set-backup-export.sh, and keeps only the newest 3 encrypted files on this
# server. The upload key may only add objects, so this server cannot delete or read back the copies in S3.
set -eu
deploy=/opt/solwise/deploy
conf=/etc/solwise/rclone.conf
staging=/srv/solwise/offsite

[ -s "$conf" ] && [ -s /etc/solwise/offsite-bucket ] || { echo "error: off-site copy is not set up (run set-backup-export.sh)" >&2; exit 1; }
bucket=$(cat /etc/solwise/offsite-bucket)

latest=$(find /srv/solwise/data/backups -maxdepth 1 -type f -name 'solwise-backup-*.tar.gz' -print | sort | tail -n 1)
[ -n "$latest" ] || { echo "error: no Solwise backup found" >&2; exit 1; }
name=$(basename "$latest").enc
if [ -f "$staging/$name" ]; then
  echo "already encrypted: $name"
else
  sh "$deploy/export-backup.sh"
fi

rclone --config "$conf" copyto "$staging/$name" "solwise-offsite:$bucket/$name" \
  --no-check-dest --s3-no-check-bucket --s3-no-head --retries 3 --low-level-retries 5
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) uploaded off-site: $name"

find "$staging" -maxdepth 1 -type f -name 'solwise-backup-*.tar.gz.enc' -print | sort | head -n -3 | xargs -r rm -f
