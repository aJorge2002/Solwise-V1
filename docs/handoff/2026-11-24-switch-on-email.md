# Continue Solwise go-live: switch on email, then the first client's free week (handoff written 2026-11-23 evening)

Copy everything in the box into a new session.

```text
You are continuing work on Solwise (code name Gambit), a Flask app in C:\Users\ajorg\Solwise V4, branch
feat/sol-everywhere-dashboard. Follow the HOW TO WORK section of docs/handoff/2026-11-23-lucrative-solwise-prompt.md
exactly (TDD, ledgers with "Ruling:" lines, never commit, push or deploy without asking, backup before deploys, plain
words, no dashes in page copy, end every reply with a short checklist).

READ FIRST: CLAUDE.md; docs/brain/03 Status.md (top entries); the end of .superpowers/sdd/2026-11-23-go-live/progress.md;
docs/free-week-runbook.md.

STATE:
- Live solwise.org runs 62ea363 (R6 chat token refresh, R7 duplicate retainer refund, retainer first payment recorded
  in any event order, deploy/set-email.sh). Check the top of 03 Status.md for anything committed or deployed after that.
- Server: ssh -i %USERPROFILE%\.ssh\lightsail-oregon.pem ubuntu@35.92.67.206; code /opt/solwise; settings
  /opt/solwise/deploy/.env; data /srv/solwise/data. Post-deploy checks: /healthz, key pages, every *.db integrity, logs.
- Messaging mode is OFF live. Twilio is a trial (owner upgrades later). Retell and the agency's Stripe not set up.
- Error page alerts (GAMBIT_ERROR_ALERTS_AGENCY) are built; the setting is not in the live .env yet.

NEXT, with the owner:
1. Owner: create the solwise-app access key (AWS IAM); add SNS HTTPS subscriptions solwise-inbound ->
   https://solwise.org/hooks/ses/inbound and solwise-events -> https://solwise.org/hooks/ses/events; add the
   alerts@solwise.org alias in Google Workspace; run (hidden prompt)
   ssh -t ... "sudo bash /opt/solwise/deploy/set-email.sh"
2. You: add GAMBIT_MESSAGING_MODE=live and GAMBIT_ERROR_ALERTS_AGENCY=1 to the live .env (backup first, ask before the
   restart), restart, check the SNS subscriptions show Confirmed, send a test email to the owner, check Clients, Health.
3. Owner: UptimeRobot on https://solwise.org/healthz. Twilio upgrade and Trust Hub primary profile (carriers take
   days, so start early). Retell account, agency Stripe; then docs/free-week-runbook.md with one real client.
```
