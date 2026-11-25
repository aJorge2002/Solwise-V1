# Release easier automations (handoff written 2026-11-24, after the overnight build)

Branch `feat/easier-automations` (from `5ec66fc`), 5 commits, NOT pushed, NOT deployed. Full suite 5,860 passed, 1 skip.
Ledger with every `Ruling:` line: `.superpowers/sdd/2026-11-24-easier-automations/progress.md`.
Spec: `docs/superpowers/specs/2026-11-24-easier-automations-design.md`.

## What is in it
- Builder: build your own (starts off), change every step and the trigger, move, remove, add steps.
- Sol builds an automation from one sentence (Claude, schema limited to Solwise's own kinds, saved off, AI ledger).
- 15 ready made automations grouped by trade (new: missed call text back, welcome a new lead, thank you, referral,
  win back, no show by email, checkup recall, seasonal tune up).
- Stop steps: only if tagged, stop if tagged, stop if they booked.
- Another app sends it (secret address `/hooks/automation/<token>`), Send to another app (OFF by default).
- Email a list page (one email to everyone with a tag, repeat guard, past sends).

## Owner decisions first
1. Send to another app sends contact details to an address the owner types. `01 Architecture Rules.md` says contact
   details never go to outside services. Approve (add a dated exception, then `GAMBIT_AUTOMATION_SEND_TO_APP=on`)
   or leave it off.
2. Sol uses the shared AI limit ($0.10 per member per day by default): only a few builds a day until it is raised.

## Release steps (owner approves each)
1. Read the diff (`git diff 5ec66fc..feat/easier-automations`), click through the Automations pages locally.
2. Merge into `feat/sol-everywhere-dashboard`, push to `backup`.
3. Deploy with a backup first: crm.db goes v7 to v8 on first open (two new tables, additive). Check /healthz, key
   pages, every *.db integrity, logs. Optional .env: `GAMBIT_AUTOMATION_CLAUDE_MODEL` (else Outreach's model).
4. Live check: Sol builds one automation for a test client; Email a list to a one person tag.

## Not done (needs the owner or too big for one night)
Live $1 Stripe check; Twilio and Retell; Outreach follow up emails (needs Gmail read scope); funnels and landing
pages; white label and rebilling; true if/else branches; "send me a test first" on Email a list.
