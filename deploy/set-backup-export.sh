#!/bin/bash
# 2026-11-28: set up the nightly encrypted backup copy to Amazon S3 (docs/deploy-lightsail.md, "Off-site copy").
# Asks for the S3 bucket and the upload-only access key at prompts (the secret stays hidden), makes the backup
# encryption key if there is none yet and shows it ONCE so the owner can save it, then restarts the app so it can
# encrypt. Secrets never go on a command line, into shell history or into the repository.
# Run on the server: sudo bash /opt/solwise/deploy/set-backup-export.sh
set -euo pipefail
DEPLOY=/opt/solwise/deploy
ENV=$DEPLOY/.env
CONF_DIR=/etc/solwise
[ "$(id -u)" -eq 0 ] || { echo "Run it with sudo. Nothing changed."; exit 1; }
cd "$DEPLOY"

read -r -p "S3 bucket name (for example solwise-offsite-backups), then press Enter: " BUCKET
[[ "$BUCKET" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]] || { echo "That is not an S3 bucket name. Nothing changed."; exit 1; }
read -r -p "Paste the Access key ID (starts with AKIA), then press Enter: " AWS_KEY
read -r -s -p "Paste the Secret access key (it stays hidden), then press Enter: " AWS_SECRET
echo
[[ "$AWS_KEY" =~ ^AKIA[A-Z0-9]{16}$ ]] || { echo "That Access key ID does not look right. Nothing changed."; exit 1; }
[[ "$AWS_SECRET" =~ ^[A-Za-z0-9/+]{40}$ ]] || { echo "That secret does not look like one AWS secret (pasted twice?). Nothing changed."; exit 1; }

if ! command -v rclone >/dev/null 2>&1; then
  echo "Installing rclone (the uploader)..."
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq rclone >/dev/null
fi

umask 077
mkdir -p "$CONF_DIR"
# printf is a shell builtin: the secret is never an argument of another program.
printf '[solwise-offsite]\ntype = s3\nprovider = AWS\naccess_key_id = %s\nsecret_access_key = %s\nregion = us-west-2\nno_check_bucket = true\n' \
  "$AWS_KEY" "$AWS_SECRET" > "$CONF_DIR/rclone.conf"
printf '%s\n' "$BUCKET" > "$CONF_DIR/offsite-bucket"
chmod 600 "$CONF_DIR/rclone.conf" "$CONF_DIR/offsite-bucket"
unset AWS_SECRET

if grep -qE '^SOLWISE_BACKUP_KEY=.+' "$ENV"; then
  echo "A backup encryption key is already set; keeping it."
else
  cp "$ENV" "$ENV.before-backup-key-$(date -u +%Y%m%dT%H%M%SZ)"
  KEY=$(docker compose exec -T app python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
  [[ "$KEY" =~ ^[A-Za-z0-9_-]{43}=$ ]] || { echo "Could not make a key. The S3 settings are saved; run this again."; exit 1; }
  if grep -q '^SOLWISE_BACKUP_KEY=' "$ENV"; then
    KEY="$KEY" awk 'BEGIN{k=ENVIRON["KEY"]} /^SOLWISE_BACKUP_KEY=/{print "SOLWISE_BACKUP_KEY=" k; next} {print}' "$ENV" > "$ENV.tmp"
    cat "$ENV.tmp" > "$ENV" && rm -f "$ENV.tmp"
  else
    printf 'SOLWISE_BACKUP_KEY=%s\n' "$KEY" >> "$ENV"
  fi
  echo
  echo "Backup encryption key (shown only now). Save it in your password manager as \"Solwise backup key\"."
  echo "Without it the copies in S3 cannot be opened, and it must not live only on this server:"
  echo
  echo "    $KEY"
  echo
  unset KEY
  read -r -p "Press Enter once it is saved (the screen is then cleared)... " _
  clear
fi

docker compose up -d app >/dev/null 2>&1
echo "Saved. The app is restarting with the key. Next: sudo sh $DEPLOY/export-offsite.sh"
