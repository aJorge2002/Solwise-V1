#!/bin/bash
# Asks for the Claude API key and switches Outreach to Claude (Sonnet 5.5) in Solwise's settings.
# The key is never shown on screen or written anywhere but the settings file.
# Run on the server: sudo bash /opt/solwise/deploy/set-claude.sh   (then restart: cd /opt/solwise/deploy && sudo docker compose up -d)
set -e
ENV=/opt/solwise/deploy/.env
if grep -q '^ANTHROPIC_API_KEY=' "$ENV"; then
  echo "A Claude key is already there. Nothing changed."
  exit 1
fi
read -r -s -p "Paste the Claude API key (it stays hidden), then press Enter: " KEY
echo
[[ "$KEY" =~ ^sk-ant-[A-Za-z0-9_-]{20,}$ ]] || { echo "That does not look like one Claude API key (pasted twice?). Nothing changed."; exit 1; }
CHOICE=""
if grep -q '^OPENAI_API_KEY=' "$ENV" && ! grep -q '^GAMBIT_OUTREACH_AI=' "$ENV"; then
  CHOICE="GAMBIT_OUTREACH_AI=claude\n"
fi
printf "# 2026-11-23: Outreach on Claude (Sonnet 5.5), prices in USD per million tokens\n${CHOICE}ANTHROPIC_API_KEY=%s\nGAMBIT_OUTREACH_CLAUDE_MODEL=claude-sonnet-5-5\nGAMBIT_OUTREACH_CLAUDE_PRICE_INPUT_USD_PER_MTOK=2.00\nGAMBIT_OUTREACH_CLAUDE_PRICE_OUTPUT_USD_PER_MTOK=10.00\nGAMBIT_OUTREACH_SEARCH_USD_PER_1000=10.00\n" "$KEY" >> "$ENV"
grep -q '^GAMBIT_OUTREACH_RUN_MAX_USD=' "$ENV" || printf "GAMBIT_OUTREACH_RUN_MAX_USD=3.00\n" >> "$ENV"
unset KEY
echo "Saved. Restart Solwise to use it: cd /opt/solwise/deploy && sudo docker compose up -d"
