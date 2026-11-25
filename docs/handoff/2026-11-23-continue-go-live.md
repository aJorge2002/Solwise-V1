# Continue Solwise go-live (handoff written 2026-11-23)

Copy everything in the box into a new session.

```text
You are continuing work on Solwise (code name Gambit), a Flask app in C:\Users\ajorg\Solwise V4, branch feat/sol-everywhere-dashboard. The full goal and the owner's working rules are in docs/handoff/2026-11-23-lucrative-solwise-prompt.md: read it first and follow its HOW TO WORK section exactly (TDD, ledgers with "Ruling:" lines, never commit, push or deploy without asking, backups before deploys, plain words, no dashes in page copy, end every reply with a short checklist).

READ FIRST, in this order:
1. CLAUDE.md, docs/brain/03 Status.md (CURRENT entry at the top), docs/brain/02 Decisions.md (latest entries).
2. .superpowers/sdd/2026-11-23-go-live/progress.md: everything done on 2026-11-23 (AWS, Google, Twilio trial, deploy, rulings).
3. .superpowers/sdd/2026-11-23-phase2-messaging/progress.md, -phase2-capture/progress.md, -phase2-crm/progress.md: three helpers fixed the known gaps in parallel, each owning separate files. Check each ledger for items NOT marked done and for "Needs outside my area:" lines.

STATE AT HANDOFF:
- Live solwise.org runs 0acbf9c (all Phase 2 work; committed, pushed to the backup remote, deployed 2026-11-23 with crm.db v7). The working tree may hold only notes changed after that. Live settings file: /opt/solwise/deploy/.env. Server: ssh -i %USERPROFILE%\.ssh\lightsail-oregon.pem ubuntu@16.148.95.73; code /opt/solwise; data /srv/solwise/data.
- Live has: GAMBIT_INTEGRATIONS_KEY, Google OAuth (project solwise-515619, Internal), Gmail connected for adrian@solwise.org (Outreach sends from it), opt-out secret, GAMBIT_SES_REPLY_DOMAIN. Agency #1 "Solwise" (owner adrian@solwise.org). Messaging mode is OFF.
- AWS us-west-2 (account 537101772064): solwise.org and reply.solwise.org verified, SES production access approved (50,000/day), bucket solwise-inbound-mail (30-day expiry, SES-only bucket policy), SNS topics solwise-inbound and solwise-events (no subscriptions yet), configuration set "solwise", active receipt rule set "solwise", IAM user solwise-app with the guide's policy and NO keys.
- Twilio: trial account in the owner's name (sole proprietor, no EIN); upgrade after the first retainer; the owner's LLC (different name) comes later and will provide the EIN for the agency's primary Trust Hub profile.
- Uncommitted in the working tree: my small fixes (deploy guide path, connect failures logged at WARNING, money statement in web/app.py) plus all three helpers' Phase 2 work and the provider doc fixes (Twilio A2P ISV and sole proprietor flow, Port In PN sid, Twimlets Record action, SES bounce lookup by messageId, S3 continuation, Stripe invoice.parent.subscription_details, async checkout events, corrected fee constants).

NEXT STEPS:
0. All three helpers finished and their cross-area changes are applied. The independent review's R1 to R5 and R8 are fixed; R6 is fixed in the working tree after the 0acbf9c release (not committed or deployed: run the full suite, then ask the owner). R7 (refund or flag a cancelled duplicate retainer's first charge) is left: do it test-first. Then run the full suite in the background (about 12 minutes); the last run's output is in the scratchpad file suite-final.txt if this session saved it, else run it again.
1. Finish any helper item not done in the three ledgers (same rules: failing test first).
2. Apply every "Needs outside my area:" change (for example: public booking/form/chat/pay routes call the crm agency_active check for suspended agencies; public page templates get the Report abuse link; crm/admin.py set-messaging gets --primary-profile; deploy guide Stripe events list adds checkout.session.async_payment_succeeded and async_payment_failed).
3. Stop the owner's local server if running, then run the full suite (python -m pytest -q, about 8 minutes) until green.
4. Independent review of the whole working-tree diff on the most capable model (fresh reviewer, give it the code not your conclusions), one fix pass, suite green again.
5. Update 03 Status.md and 02 Decisions.md (under 10 lines each) and the go-live ledger.
6. Ask the owner before committing, pushing to the backup remote, and deploying (backup first, docs/deploy-lightsail.md part 4, then /healthz and every database's integrity).
7. Then, with the owner: switch on email messaging (owner makes the solwise-app access key and pastes it through a hidden prompt like /opt/solwise/deploy/set-google.sh; run set-messaging with --aws-account 537101772064 --bucket solwise-inbound-mail --sender-domain solwise.org --sender-email alerts@solwise.org after the owner adds that alias in Google Workspace; GAMBIT_MESSAGING_MODE=live; subscribe the SNS topics to https://solwise.org/hooks/ses/inbound and /hooks/ses/events; add a client and send a test email). Uptime monitor (owner creates the UptimeRobot account). Retell and the agency's Stripe when the owner has a client.

Start by reading the files above, then tell the owner in a short checklist what is done, what is left, and begin step 1.
```
