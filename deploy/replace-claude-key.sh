#!/bin/bash
# Replaces the Claude API key in Solwise's settings (for example with a new workspace key) and restarts Solwise.
# The key is never shown on screen or written anywhere but the settings file.
# Run on the server: sudo bash /opt/solwise/deploy/replace-claude-key.sh
set -e
ENV=/opt/solwise/deploy/.env
grep -q '^ANTHROPIC_API_KEY=' "$ENV" || { echo "No Claude key is set yet: run set-claude.sh instead. Nothing changed."; exit 1; }
read -r -s -p "Paste the new Claude API key (it stays hidden), then press Enter: " KEY
echo
[[ "$KEY" =~ ^sk-ant-[A-Za-z0-9_-]{20,}$ ]] || { echo "That does not look like one Claude API key (pasted twice?). Nothing changed."; exit 1; }
cp "$ENV" "$ENV.before-key-change"
chmod 600 "$ENV.before-key-change"
sed -i "s|^ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=$KEY|" "$ENV"
unset KEY
cd /opt/solwise/deploy && docker compose up -d >/dev/null 2>&1
echo "Saved, and Solwise restarted. You can close this window."
