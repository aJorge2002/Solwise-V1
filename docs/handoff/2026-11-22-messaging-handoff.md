# Handoff: Solwise V4, replacing GoHighLevel (paused 2026-11-22)

Paste the "Start prompt" at the bottom into a new Claude Code session opened in `C:\Users\ajorg\Solwise V4`.
Everything below is the state at the pause; the new session should read it, then the files it points to.

## Where the work lives (important)

- **Nothing is committed.** All of project 1 and project 2 is uncommitted work in this folder on branch
  `feat/sol-everywhere-dashboard` (last commit `baf935a`). Run `git status` to see about 46 changed or new paths.
- The owner's standing rule: **never commit without the owner's go-ahead.** Ask before committing.
- If the new session is on **another computer**, this work is not there. Either commit and push first (with the owner's
  go-ahead) or copy the whole folder. The step ledgers live in `.superpowers/sdd/` (git-ignored on purpose, via
  `.git/info/exclude`), so copy that folder too.
- Claude's notes about the owner (memory) are in `C:\Users\ajorg\.claude\projects\C--Users-ajorg-Solwise-V4\memory\`;
  key points are copied into "Working rules" below in case the new account does not see them.

## The big picture

The owner runs an AI consulting agency with a 5-phase offer (free week, get found and booked, never lose a lead, AI on
calls and chat, monthly retainer). Goal: **Solwise replaces GoHighLevel (GHL)** and becomes the all-in-one hub where
people and AI agents run the agency; used in-house first, then sold to businesses and agencies. GHL tiers A and B are
split into 8 projects (order agreed): 1 accounts + CRM, **2 email and phone service**, 3 reviews, 4 capture (forms,
booking, chat widget), 5 workflows and pipeline, 6 Retell + results reporting, 7 money, 8 client phone app.

## Project 1: Agency and client accounts + CRM: BUILT, NOT COMMITTED

- Design `docs/superpowers/specs/2026-11-22-crm-foundation-design.md` (owner approved), plan
  `docs/superpowers/plans/2026-11-22-crm-foundation.md`, ledger `.superpowers/sdd/2026-11-22-crm-foundation/progress.md`
  (every ruling and the deferred minors).
- Code `src/gambit/crm/`, pages `src/gambit/web/agency_routes.py` + `templates/agency/`, `static/agency.css`; tests
  `tests/test_crm_*.py` (not `test_crm_import.py` / `test_crm_web.py`, which are older, unrelated tests),
  `tests/test_agency_web.py`, helper `tests/agency_support.py`.
- Two independent reviews done; all Critical/Important fixed. Full suite was 5,179 passed + 1 skip at that point.
- Deferred minors (owner may want later): approvals page shows action + count only; no page to edit an agent's
  permissions or a template; activity log shows raw user ids; contact search puts text in the URL; open redirect via a
  form's `back` after an error; huge `?page=` gives a 500; editing a contact to a duplicate email shows no link.

## Project 2: Email and phone service: 8 OF 11 TASKS BUILT, NOT COMMITTED

- Design `docs/superpowers/specs/2026-11-22-messaging-design.md` (owner approved), plan
  `docs/superpowers/plans/2026-11-22-messaging.md`, **ledger `.superpowers/sdd/2026-11-22-messaging/progress.md`**
  (read it first: every ruling, and the review findings still to fix).
- Owner's decisions: Solwise owns each client's number (Twilio); clients keep their number and forward missed calls
  ("port later"); runs in the app with a Twilio safety net; **texts may start only with opted-in contacts, emails also
  with unknown ones, replies always unless opted out**; clients without an EIN supported; build method "native + 2
  checks" (independent review after task 5 and a final one).
- Built: tasks 1-8 (settings and schema v2, Twilio/AWS clients and fakes, webhook verification, sending rules, outbox +
  worker + back-fill + alerts + runtime wiring, numbers and calls, A2P texting, email). Code `src/gambit/messaging/`,
  `src/gambit/web/hooks_routes.py`, wiring in `src/gambit/web/app.py` (search `MESSAGING_RUNTIME`); tests
  `tests/test_messaging_*.py`, helper `tests/messaging_support.py`.
- Messaging is **off by default** (`GAMBIT_MESSAGING_MODE` unset), so the live server is unaffected.
- Last test state: all 109 messaging + guard tests pass; last full suite had one failure that is now fixed
  (`tests/test_paid_endpoints_closed.py` lists the new public webhook routes); **run the full suite again first**.

### Next steps, in order

1. **Fix the checkpoint review findings** (listed in the ledger under "Checkpoint review (after Task 5)"), each with a
   failing test first, then the full suite:
   - C1 quiet hours not re-checked at send time; retries ignore them; store `automatic = automatic or agent`.
   - C2 timeout / 5xx retried, so a text or email can go twice; retry only when the request surely never landed,
     otherwise leave it `sending` for `recover_stuck` + the FINDER; do not retry 4xx.
   - C3 STOP lock bypass (unknown then opted_in, also via CSV import); allow sms opted_in only after a later START.
   - I1 rows without a sender starve the queue; I2 worker re-runs in-flight webhook events (never retry voice kinds);
     I3 FINDER network call inside the write lock; I4 webhooks not tied to the owning account / SNS topic allowlist;
     I5 `webhook_events` keep texts forever (purge, blank when done, remove on contact delete); I6 back-fill unbounded,
     heartbeat only at tick ends, `SealError` not caught.
   - Minors to take: `/healthz` 503 when the worker is off; KeyError approving `message.send` with messaging off;
     mask secrets as "set". Live-test note: Twilio media/recording URLs redirect to storage hosts (opener blocks
     redirects).
2. **Ask the owner** (reviewer's flag): members may currently text anyone who ever texted **or called**, with no time
   limit. Proposed tighter rule: "texted first, or called in the last 30 days". Use the owner's answer.
3. Task 9 (inbox, call log, messaging setup, usage, health pages), Task 10 (deletes and porting), Task 11 (notes and
   the deploy/account setup guide), per the plan.
4. Final independent review of all of project 2 (most capable model), one fix pass, full suite.
5. Tell the owner what to do outside Solwise before a live test (Twilio upgrade + Trust Hub primary profile; AWS SES
   production access in us-west-2, agency domain, IAM user, S3 bucket, SNS topics `solwise-inbound` / `solwise-events`).
6. Then ask the owner about committing.

### How the build is being run

- Skill flow: superpowers `executing-plans` (native) with `test-driven-development`. Ledger helpers:
  `bash ~/.claude/plugins/cache/claude-plugins-official/superpowers/7.0.2/skills/executing-plans/scripts/task-done
  "$PWD/docs/superpowers/plans/2026-11-22-messaging.md" <N> baf935a -- python -m pytest <tests> -q`
  (BASE stays `baf935a` because nothing is committed).
- Tests: `python -m pytest -q` (full suite about 7 minutes; run it in the background). Never run app or store code
  outside pytest: it would write to the owner's real `%LOCALAPPDATA%\Gambit` folder. For a browser check, use a
  scratch launcher that points `LOCALAPPDATA` and every `GAMBIT_*_DB_PATH` at a temp folder (project 1 used one; see
  the `solwise-v4-agency` entry in `.claude/launch.json`, whose script was in an old scratchpad and must be recreated).
- Gotchas learned: don't name new test files `tests/crm_support.py` or `tests/test_crm_web.py` (they already exist);
  long inline Python in Bash heredocs sometimes fails to parse, so write scripts to a file first.

## Working rules from the owner (memory)

- End every reply with a brief progress checklist; wait for the owner before committing.
- The owner is in California: quote USD and US-West regions.
- Test helpers only inside pytest (see above).
- Project rules: read `docs/brain/00 Overview.md` and `03 Status.md` at session start; check `01 Architecture Rules.md`
  and `02 Decisions.md` before changing how things work; on "wrap up", update `03 Status.md` and `02 Decisions.md`
  (under 10 lines each). `03 Status.md` has **not** been updated for projects 1 and 2 yet: do it at the next wrap-up.
- The owner prefers less text and more direction in the product, plain language, no dashes in page copy.

## Start prompt (paste this)

> I'm continuing work from another account. Read `docs/handoff/2026-11-22-messaging-handoff.md`, then
> `.superpowers/sdd/2026-11-22-messaging/progress.md`, `docs/superpowers/specs/2026-11-22-messaging-design.md` and
> `docs/superpowers/plans/2026-11-22-messaging.md`. Run `git status` and the full test suite to confirm the state.
> Then continue project 2 exactly where it stopped: first the checkpoint review fixes (each with a failing test
> first), then ask me the texting question in the handoff, then tasks 9 to 11, then the final independent review.
> Use superpowers executing-plans (native) with test-driven development, keep the ledger, and don't commit without
> asking me.
