#!/bin/bash
# Stores an agency's own Stripe key and webhook signing secret (for client invoices and retainers), sealed in crm.db.
# Neither is shown on screen, written to a file or kept in the shell history. Running it again replaces both
# (for example test mode first, then live).
# Run on the server: sudo bash /opt/solwise/deploy/set-agency-stripe.sh   (agency 1 unless a number is given)
set -e
AGENCY="${1:-1}"
[[ "$AGENCY" =~ ^[0-9]+$ ]] || { echo "The agency must be a number. Nothing changed."; exit 1; }
cd /opt/solwise/deploy
read -r -s -p "Paste the Stripe restricted key (rk_...) (it stays hidden), then press Enter: " STRIPE_KEY
echo
STRIPE_KEY="$(printf '%s' "$STRIPE_KEY" | tr -d '[:space:]')"   # a pasted space or Windows line ending is dropped
[[ "$STRIPE_KEY" =~ ^(rk|sk)_(test|live)_[A-Za-z0-9_]{20,}$ ]] || { echo "That does not look like one Stripe key (pasted twice?). Nothing changed."; exit 1; }
read -r -s -p "Paste the webhook signing secret (whsec_...) (it stays hidden), then press Enter: " STRIPE_WHSEC
echo
STRIPE_WHSEC="$(printf '%s' "$STRIPE_WHSEC" | tr -d '[:space:]')"
[[ "$STRIPE_WHSEC" =~ ^whsec_[A-Za-z0-9_+/=]{20,}$ ]] || { echo "That does not look like one webhook signing secret. Nothing changed."; exit 1; }
MODE=live
STRIPE_KEY_START="${STRIPE_KEY:0:8}"; STRIPE_KEY_LEN="${#STRIPE_KEY}"   # shown after saving, to confirm the right key (never the rest)
[[ "$STRIPE_KEY" == *_test_* ]] && MODE=test
export STRIPE_KEY STRIPE_WHSEC
docker compose exec -T -e STRIPE_KEY -e STRIPE_WHSEC app python -m gambit.crm.admin set-stripe --agency "$AGENCY" \
  --key env:STRIPE_KEY --webhook-secret env:STRIPE_WHSEC
unset STRIPE_KEY STRIPE_WHSEC
echo "Saved for agency $AGENCY ($MODE mode). No restart needed. Key starts ${STRIPE_KEY_START}..., length ${STRIPE_KEY_LEN}."
