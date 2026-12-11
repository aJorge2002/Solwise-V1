# Phase 3e review: AI agents and Set up pages (2026-11-25)

Reviewer: independent senior review, read only. Package: `.superpowers/sdd/2026-11-25-ui-revamp-phase3/phase3e-review.diff`
(base 5d7a7e8, uncommitted, untracked files included), checked against the live worktree `.worktrees/ui-revamp-phase3`,
spec 8.11, 10, 13, 14, 15 (4a, 4b), 16 (3e), R12, R19 and R20, and the ledger (every `Task 3e*: Ruling:` line weighed).
Paths are relative to the worktree. Focused suite: `test_ui_agents`, `test_agents_web`, `test_ui_click_paths`,
`test_ui_templates`, `test_ui_links`: 185 passed. Probes: two throwaway pytest files in the session scratchpad
(`probe_3e.py`, `probe_3e_pages.py`) that load `tests/conftest.py` as a plugin (the real data folder guard on) and use the
`env`, `world` and `a_draft` fixtures of `test_agents_web.py`. No app run outside pytest, no source or test file changed.

Counts: Critical 1, Important 2, Minor 7.

## What holds up (checked, no finding)

- Time formats in R12: `crm._now()` is `store.clock()` = `utc_now_text()` (`2026-11-26T03:48:32+00:00`, probed), and
  `add_workflow` writes `created_at = crm._now()`, so `created_at` and the computed `since`
  (`fromisoformat(...) - 60s`, `.isoformat()`) have the same shape and compare correctly as text. A clock that returns
  `Z` or a naive stamp also stays consistent (both sides come from the same clock).
- R12 permission and scope: `recent()` runs inside `crm._read(..., client_id=...)` (principal, then `_client` checks the
  client belongs to this agency and is visible), and calls `workflows._require_manage(p)` before the SELECT. The SELECT
  filters `client_id`, so no cross client match. A deleted automation is gone from `workflows`, so it is never returned.
  A rename to another name drops it from the match (renaming an old automation to the card title does not match either,
  since `created_at` is old). Probed: staff `op=start` gets 404 and makes nothing.
- `turn_off` scope: one `crm._run(..., "workflow.manage", client_id=...)` write; the workflow must match `id AND
  client_id` and have an AI step, else `NotFound`. Runs and the drop are keyed by `workflow_id`. Active runs counted
  before the UPDATE; the run UPDATE matches the same set inside the same IMMEDIATE transaction, so `stopped` is exact.
- Drafts of stopped runs cannot go out: `_sweep` closes open jobs whose run is not `active`, `send_draft` refuses when
  the run is not `active` ("This automation stopped..."), and `_write`'s auto send branch rechecks the run. A job that is
  `working` at Turn off in approve mode becomes a draft (the approve branch does not recheck the run), shows until the
  next agents tick, and Send on it is refused; nothing is sent. Engine `_advance` rereads `status` inside its own
  transaction, so the IMMEDIATE lock orders it against Turn off.
- Route ops `on` and `off`: the id must be in `agents.agents(...)` for this client, else 404 (probed with a plain
  automation and with no `workflow`). Staff gets 404 on both (probed; `update_workflow` and `turn_off` refuse through
  `workflow.manage`). POST without `csrf` gets 403 and leaves the agent on (probed). An unknown `card` on `op=start`
  is refused by `start_agent` before `CARDS[card]` is read.
- Notice action: `{"endpoint": "agency_ai_agents", "values": {"client_id"}, "fields": {"op": "on", "workflow": int},
  "word": "Turn back on"}` matches `NOTICE_ENDPOINTS` and `_fields_ok` exactly; `notice_action_now` rechecks it every
  render.
- Notice grammar (spec 8.11): 1 gives "1 person it was working on was stopped", N gives "N people ... were stopped",
  zero counts drop their clause, both zero gives "Turned off. Nobody was waiting.", and the "New people start again. The
  N stopped people do not." line follows only when someone was stopped (ruling 3e.1).
- Set up pages, form by form (old and new templates compared token by token for `name=`, `value=`, `enctype`, `{% if %}`,
  `{% for %}`, `checked` and `selected` expressions, `is_admin` and `can` checks): every field name and value is the
  same on messaging (search, buy, routing, test_call, a2p_submit with all fields, a2p_refresh, a2p_code, domain_add,
  domain_check, port_submit with `enctype="multipart/form-data"`, port_refresh, release with `confirm`, `number_id`,
  `op`, `csrf` now rendered by the `confirm` macro), booking (slug, person_add, person_update, person_disconnect,
  type_add, type_update, `<day>_on`, `<day>_start`, `<day>_end` with the same defaults), forms (form_add,
  form_update, `field_<key>` and `field_field:<id>`), brand (brand with `enctype`, slug, add_domain, remove_domain),
  chat and sol_replies. No `{% if %}` condition changed; ai_agents gains `is_admin` around Turn on and off. New
  `action=` values point at the same endpoint the form was served from; none of those routes reads `request.args` on a
  POST.
- Duplicate ids: none on any 3e page with the probe world (ai agents with and without `?card=`, messaging, booking,
  forms, chat, Sol answers, brand, Set up). `_booking_type_fields` uses `'new'` for the add form and the type id
  otherwise; hours use `p.id` or `'new'`. One case outside the probe world is M2.
- Main choices (R22 helper): messaging 2, booking 2, forms 1, chat 1, Sol answers 1, brand 3, Set up 2. AI agents is I2.
- R20: no test outside the revamp changed; `test_ui_links` pin shrinks by `btn-danger` (ruling 3e.2), MIGRATED and the
  legacy-free list only grow.
- `step` macro: `step_id` is optional and only emitted when given; existing callers are unchanged.

## Critical

### C1. Turn off does not cancel the morning held message once the engine has ticked; the notice then says "Nobody was waiting"
`src/gambit/automations/agents.py:688-694`

What is wrong: `turn_off` drops queued outbox rows only for runs that are `active` at the moment of Turn off. Every one
of the six cards ends with the AI step, so after a message is queued (an approved draft through `send_draft`, or an
auto send through `_write`) the run is resumed to the next step and the engine's next tick finishes it as `done`
(`engine._advance`, `finish("done")`). The queued row, held by `next_allowed` until 8 am, belongs to a `done` run, so
`_drop_queued` is never called for it.

Failure scenario (probed): the owner sends an agent's draft at 10 pm (spec 10: it waits until 8 am). The engine ticks
(seconds later in production). The owner presses Turn off. Result: `{"stopped": 0, "held": 0}`, the notice says "Turned
off. Nobody was waiting.", and the outbox row `wf:1:0:email` is still `queued`; it goes to the customer at 8 am. For an
agent that sends by itself (still reachable through `?card=` and the builder), the message the owner never saw goes out
after they turned the agent off. This is the core promise of R19 ("cancels their messages still waiting in the queue")
and the turn_off unit test named in spec 15 ("a morning held row is `cancelled` after Off").

Why the tests miss it: `test_turn_off_counts_waiting_messages_that_did_not_go` calls `turn_off` before any engine tick
(the run is still `active` at step 1), and it asserts only `got["held"] == queued`, which also passes when `queued` is 0.
It never asserts the row's status.

Suggested fix: cancel queued rows for every run of this workflow that can still hold one, not only active ones, e.g.
`SELECT id FROM workflow_runs WHERE workflow_id = ? AND (status = 'active' OR (status = 'done' AND finished_at >= ?))`
with a window of a day (quiet hours hold at most about 11 hours; retries 30 minutes), or simply every run of the
workflow that has a `queued` `wf:{run}:` row. Keep `stopped` as the count of active runs. Test: `a_draft`,
`send_draft`, push `send_after` to the morning, `engine.run_due(rt.msg)`, assert the run is `done`, then `turn_off`
and assert `held == 1` and the row is `cancelled`; also assert `queued == 1` in the existing test.

## Important

### I1. R12 returns an agent that is off, made another way, or not an agent at all, and the notice says "Your agent is on"
`src/gambit/automations/agents.py:670-678`

What is wrong: the double press match is only `client_id`, `name = card title`, `trigger` and `created_at` within 60
seconds. It does not check that the row is on, that it has an AI step, or that it approves each message.

Failure scenarios (all probed):
- Start "Answer new leads", see it in Your agents, press Turn off, then press Start again within a minute (to start
  over): no new agent, the off one is returned, and the notice says "Your agent is on. It asks you before each
  message." while the row says Off.
- Open `?card=new_leads`, pick text and "It sends by itself", Create (the agent starts off), then go back and press
  Start: the off, auto send, text agent is returned with the same "on, asks you" notice.
- An automation the member built and named "Answer new leads" with the form trigger in the last minute (no AI step) is
  returned; `agents.agents()` stays empty and "Change it" links to that plain automation.

Suggested fix: add `AND active = 1` to the SELECT and, in Python, require `_first_ai(json.loads(steps))` with
`approve` true (or compare the steps to the card's); otherwise make a new agent. Test: Start, Turn off, Start within 60
seconds gives two agents, the new one on.

### I2. AI agents page exceeds spec 13's main choice count, and no 3e page asserts its count
`src/gambit/web/templates/agency/ai_agents.html:10-25`, `tests/test_ui_agents.py`

What is wrong: spec 13 sets AI agents at 3 (job cards, your agents, drafts waiting) and says each Set up page's test
asserts at most 5 main choices by `main_choices(html)`. The drafts card renders one Send and one Skip per draft in the
body, so the count grows with drafts: 4 with one draft, 10 with four drafts (probed). No test in 3e calls
`main_choices` on any of the eight restyled pages, so the bar is not guarded (the other pages pass today: messaging 2,
booking 2, forms 1, chat 1, Sol answers 1, brand 3).

Failure scenario: a client with a busy agent and a few drafts gets a page that opens with many Send buttons above the
agents list and the job cards, the exact clutter spec 13 limits; nothing fails.

Suggested fix: show the first draft open and the rest inside a `<details class="ui-more">` "N more drafts" (or one
line "N drafts waiting" linking to Answer, where drafts already show), and add `main_choices(html) <= 5` assertions for
ai_agents (with several drafts), messaging, booking, forms, chat, sol_replies and brand.

## Minor

### M1. R12 reads outside the write transaction
`src/gambit/automations/agents.py:676-678`. The 60 second check is a `_read`, and `make_agent` opens its own
transaction afterwards. Two Start posts handled at the same time by Waitress threads both see no row and both make an
agent. A human double click usually lands after the first commit, so this is rare. Fix: wrap the check and the make in
one `crm.transaction()` (the read and `make_agent` both join the active connection under BEGIN IMMEDIATE).

### M2. The typed confirm field id repeats when a client has two numbers, and it lost its phone keyboard
`src/gambit/web/templates/agency/messaging.html:195` with `_ui.html:93-94`. The `confirm` macro gives every typed input
`id="confirm-confirm"`. After a number move completes, the page shows a Release card for the old number and the new
one, so two inputs share the id and the second label focuses the first field. The old field also had
`inputmode="tel"` and `maxlength="40"`. Fix: let the macro take an id suffix (`typed=(label, "confirm", l.id)`), and an
optional `inputmode`.

### M3. The `?card=` make form is kept but nothing links to it any more
`src/gambit/web/templates/agency/ai_agents.html:29-50, 79-96`. The old "Use this" links were the only way in; the new
job rows have Start only, so `op=make` (custom words, text or email, "It sends by itself") is reachable only by typing
the URL. Ruling 3e.1 keeps it for "the change its words first path", which no longer has a door. Either add a small
"Change the words first" text link per job row (watch R22 text links), or record in the ledger that the form is kept
for old tests only and the builder is the way to change words and approval.

### M4. Agent rows dropped the prompt, sent this month and replies this month
`src/gambit/web/templates/agency/ai_agents.html:58-75`. The old table showed them; spec 8.11 lists the row as name, On or
Off, button and drafts waiting, so this follows the spec. But `agents.agents()` still runs two COUNT queries per agent
for numbers nobody sees. Either show "N sent, N replied this month" in the row sub line (the proof the agent works) or
note the drop in the ledger.

### M5. Click paths 4a and 4b run from Home only
`tests/test_ui_click_paths.py:223-244`. Spec 12 gives both a Today path ("row shortcut Set up > AI agents step >
Start/Turn off", 3 presses) and spec 15 asks for each task from Home and from Today. Earlier phases also skipped some
Today variants, so this follows precedent. Fix: add `test_task4a_..._from_today` and `test_task4b_..._from_today`.

### M6. "Colour" is British spelling on the brand page
`src/gambit/web/templates/agency/brand.html` (the intro sentence and the field label). Kept word for word by ruling
3e.2, but the copy rule is US English. Fix: "color" in both places (check any test that pins the old word, R20 ledger
line).

### M7. The Start notice says "on" while the server switch is off
`src/gambit/web/messaging_routes.py:342-343`. With `GAMBIT_AI_AGENTS` off, Start shows "Your agent is on. It asks you
before each message." next to the alert "AI agents are switched off on this server". The alert explains it, but the two
lines disagree. Fix if wanted: when `not workflows.ai_agents_on()`, say "Your agent is saved. It starts once AI agents
are on."

## Declined to judge

- Visual layout, spacing and screenshots of the eight restyled pages (no capture run in this review).
- The 25 word paragraph rule on the restyled pages (several Set up paragraphs are kept word for word by ruling 3e.2).
- Whether dropping the agent row metrics (M4) is what the owner wants; the spec allows it.
- Full suite timing and shard results (`full-3e.txt`); only the focused files above were run.
- Behavior of `campaigns.stop` or Stop it, which share `_drop_queued` but are not changed in 3e.

## Verdict

Not ready to merge as is. C1 breaks the R19 promise in the normal case (any engine tick between the send and Turn
off), lets a held message reach a customer after Turn off, and tells the owner nothing was waiting; it needs the fix
and a test that ticks the engine first. I1 and I2 should be fixed in the same pass (both small). The Set up page
restyles keep every form, field, op, `enctype` and permission check; the minors can follow.
