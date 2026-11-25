#!/bin/bash
# Asks for the solwise-app AWS access key and stores it, sealed, in Solwise's agency #1 email settings.
# The secret is never shown on screen, never written to a file and never kept in the shell history.
# Run on the server: sudo bash /opt/solwise/deploy/set-email.sh
set -e
cd /opt/solwise/deploy
read -r -p "Paste the Access key ID (starts with AKIA), then press Enter: " AWS_KEY
read -r -s -p "Paste the Secret access key (it stays hidden), then press Enter: " AWS_SECRET
echo
[[ "$AWS_KEY" =~ ^AKIA[A-Z0-9]{16}$ ]] || { echo "That Access key ID does not look right. Nothing changed."; exit 1; }
[[ "$AWS_SECRET" =~ ^[A-Za-z0-9/+]{40}$ ]] || { echo "That secret does not look like one AWS secret (pasted twice?). Nothing changed."; exit 1; }
export AWS_SECRET
docker compose exec -T -e AWS_SECRET app python -m gambit.crm.admin set-messaging --agency 1 \
  --aws-key "$AWS_KEY" --aws-secret env:AWS_SECRET --aws-account 537101772064 \
  --bucket solwise-inbound-mail --sender-domain solwise.org --sender-email alerts@solwise.org
unset AWS_SECRET
echo "Saved. Here is what Solwise now has (secrets are not shown):"
docker compose exec -T app python -m gambit.crm.admin show-messaging --agency 1
