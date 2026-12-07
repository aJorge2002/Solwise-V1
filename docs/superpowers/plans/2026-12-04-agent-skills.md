# Agent Skills Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agents keep the conversation they started: a customer's text or email reply wakes the same agent, which in one Claude call writes back and may label the customer, move the deal (next open stage or Lost) or hand over to a person, all from fixed lists checked by code.

**Architecture:** Extends `src/gambit/automations/agents.py`. A sent agent message adds a `listening` row in `agent_jobs`; the inbound text and email paths flip it to `queued`; the worker tick (`agents.run_due`) calls Claude with a widened schema, checks every action, and applies it in the same transaction as the send (or stores it on the draft for approve-each agents). crm.db v17 rebuilds `agent_jobs` for the new statuses and columns.

**Tech Stack:** Python 3, Flask, SQLite (crm.db), pytest with the existing fakes (`tests/messaging_support.World`, `FakeSdk`, `FakeLedger`).

**Spec:** `docs/superpowers/specs/2026-12-04-agent-skills-design.md` (approved 2026-12-04). Read it with this plan; section numbers below ("spec §4") refer to it.

## Global Constraints

- Only while `GAMBIT_AI_AGENTS=on`; Claude is called only from `agents.run_due` (the worker tick); no network inside any `crm.transaction()`.
- Claude gets today's redacted context only (`ai_replies.redact`), plus the turn line, allowed labels and stage names; never contact fields. Message text is never logged.
- Every send goes through `engine._send` (consent, STOP, quiet hours, readiness). Every Claude call through `ai_replies._metered_call` with purpose `ai_agent`; daily cap 200 per client still applies.
- Labels exactly: `"Interested"`, `"Not interested"`, `"Has a question"`, `"Wants a call"`. Deal values exactly: `""`, `"next"`, `"lost"`. Never a stage of kind `won`.
- A deal move by an agent starts no automation (do not call `engine._on_move`).
- New agents from job cards: `replies: 3`, `listen_days: 3`. Existing AI steps without the fields: `replies: 0` (unchanged behaviour).
- Agents listen to texts and emails only; website chat never wakes an agent and Sol's chat answers are untouched.
- `no_contact` opts the contact out of both `sms` and `email`.
- Tests: pytest only, temp folders only (memory rule: ad-hoc scripts write to the real data folder). Full suite: `python -m pytest -q`.
- Commit only when the owner says so (memory rule). Each task's "Commit" step means: stage the files and leave the commit for the owner's go-ahead; batch the message text in the task.
- Plain words in UI copy, no em dashes in user-facing text (project style).

## Review Focus

1. **Two agents listening to the same contact** (a new lead agent, then a quote agent): a reply must wake only the newest; the customer gets one answer. Test in Task 4.
2. **A customer replies while the agent's reply draft waits for approval**: the old draft is skipped ("they wrote again") and a fresh job reads the new message. Test in Task 4.
3. **A reply arrives after the run was turned off or the steps were edited**: no Claude call, the listening job closes, nothing is sent. Test in Task 3.
4. **The second reply's send collides with the first reply's outbox key** (`wf:{run}:{step}:{channel}` is unique): the reply turn must be in the key or the second reply is silently dropped. Test in Task 3.
5. **A contact with no deal** gets `deal: "next"`: ignored with a run note, the message still goes. Test in Task 6.

---

### Task 1: crm.db v17, agent_jobs rebuilt

**Files:**
- Modify: `src/gambit/crm/store.py` (SCHEMA_VERSION, `_V17_CHANGES`, `TABLES_V16`, the version ladder near line 1179)
- Modify: `tests/test_agents.py:120-125` (expects user_version 17)
- Test: `tests/test_agent_skills.py` (new)

**Interfaces:**
- Produces: `agent_jobs` with new columns `turn INTEGER NOT NULL DEFAULT 0 CHECK (turn BETWEEN 0 AND 4)`, `listen_until TEXT NOT NULL DEFAULT ''`, `channel_in TEXT NOT NULL DEFAULT '' CHECK (channel_in IN ('', 'sms', 'email'))`, `actions TEXT NOT NULL DEFAULT '{}'`; status CHECK adds `'listening'`, `'done'`; `agent_jobs_open` unique index covers `('queued', 'working', 'draft', 'listening')`; new index `agent_jobs_contact ON agent_jobs (client_id, contact_id, status)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_agent_skills.py`: `test_new_file_is_v17_with_listening_jobs` (user_version 17; inserting a row with status `listening` and `turn` 1 works; status `bogus` raises `sqlite3.IntegrityError`) and `test_v16_file_moves_to_v17_and_keeps_agent_jobs` (follow `tests/test_agents.py:130`: make a store, then in raw SQL drop `agent_jobs`, recreate it from `_V13_CHANGES`'s old DDL, insert one row, set `PRAGMA user_version = 16`; reopen with `CrmStore`; assert user_version 17 and the row survives with `turn == 0`, `actions == '{}'`).
- [ ] **Step 2: Run** `python -m pytest tests/test_agent_skills.py -q`. Expected: 2 failed.
- [ ] **Step 3: Implement** `_V17_CHANGES` as a table rebuild (create `agent_jobs_v17` with the full new DDL, `INSERT INTO agent_jobs_v17 (<old columns>) SELECT <old columns> FROM agent_jobs`, drop, rename, recreate the three old indexes with the widened open set plus `agent_jobs_contact`), `TABLES_V16 = TABLES` before any new table names (none added), ladder step `if version == 16 and set(TABLES_V16) <= tables:` then `PRAGMA user_version = 17`, `SCHEMA_VERSION = 17`. Add the "# Version 17 (2026-12-04, agent skills)" comment in the file's style.
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_agents.py -q`. Expected: all pass.
- [ ] **Step 5: Stage** `src/gambit/crm/store.py tests/test_agent_skills.py tests/test_agents.py`. Message: `feat(agents): crm.db v17, agent_jobs can listen for replies`.

### Task 2: AI step fields `replies` and `listen_days`; job cards keep going

**Files:**
- Modify: `src/gambit/automations/workflows.py:200-206`
- Modify: `src/gambit/automations/agents.py` (`make_agent`, `start_agent`)
- Modify: `src/gambit/web/messaging_routes.py:403-407`, `src/gambit/web/templates/` agent form in `ai_agents.html` and `agents_hub.html` (the form with `name="approve"`)
- Test: `tests/test_agent_skills.py`

**Interfaces:**
- Produces: AI step dict keys `replies: int` (0 to 3) and `listen_days: int` (1 to 7). `agents.MAX_REPLIES = 3`, `agents.LISTEN_DAYS = 3`. `make_agent(crm, actor, agency_id, client_id, card, name, prompt, channel, approve, keep_going: bool = True) -> int`.

- [ ] **Step 1: Write the failing tests:** `test_ai_step_fields_default_and_bounds` (saving `{"type": "ai_email", "prompt": "x"}` gives `replies == 0`, `listen_days == 3`; `replies: 9` clamps to 3; `listen_days: 0` clamps to 1, `30` to 7; a non-number becomes the default), `test_make_agent_keeps_going_by_default` (the AI step has `replies == 3`, `listen_days == 3`; with `keep_going=False`, `replies == 0`), `test_start_agent_keeps_going`.
- [ ] **Step 2: Run** them. Expected: FAIL (KeyError on `replies`).
- [ ] **Step 3: Implement.** In the `AI_STEPS` branch of workflows: `step["replies"] = min(max(int(raw.get("replies") or 0), 0), 3)` and `listen_days` likewise in 1..7 with default 3, both inside a `try/except (TypeError, ValueError)` falling back to the defaults. `make_agent` sets `replies = MAX_REPLIES if keep_going else 0`, `listen_days = LISTEN_DAYS`. The route passes `keep_going=f.get("keep_going") == "1"`. The form gets a checkbox `name="keep_going" value="1"` checked by default, label exactly "Keep the conversation going (up to 3 replies)".
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_agents.py tests/test_agents_web.py tests/test_agents_hub.py tests/test_ui_agents.py -q`. Expected: all pass.
- [ ] **Step 5: Stage.** Message: `feat(agents): AI steps can keep the conversation going (replies, listen_days)`.

### Task 3: Listen after a send; listening ends; outbox key per turn

**Files:**
- Modify: `src/gambit/automations/agents.py` (`OPEN`, `_close`, `_write`, `send_draft`, `_sweep`, new `_listen`)
- Modify: `src/gambit/automations/engine.py:95-111` (`_send` gains `turn`), `engine.py:149` (parked statuses)
- Test: `tests/test_agent_skills.py`

**Interfaces:**
- Consumes: Task 1 columns; Task 2 step fields.
- Produces: `agents.OPEN = ("queued", "working", "draft", "listening")`; `agents._listen(conn, job: Mapping, step: Mapping, now: str) -> int | None` (adds the listening row when `job["turn"] < step["replies"]`, closing any older `listening` row for the same `client_id` and `contact_id` as `done` with reason `"another agent took over"` and resuming that run; returns the new id or None); `engine._send(msg, conn, run, step_index, channel, body, subject="", appt=None, turn: int = 0) -> str` (outbox key gets `f":t{turn}"` when `turn > 0`).

- [ ] **Step 1: Write the failing tests** (fixture: copy `w` from `tests/test_agents.py:70-81` and add `world.rt` exactly as `tests/test_ai_replies.py:78-85`, plus a `numbers.buy` so texts can come in; helpers `ai(..., replies=3)`):
  - `test_a_sent_message_starts_listening_and_the_run_stays_parked`: after `run_due`, one job `sent`, one `listening` with `turn == 0` and `listen_until == now + 3 days`; the run's `step` is still the AI step; `engine.run_due` does not move it.
  - `test_no_reply_by_listen_until_closes_and_the_run_moves_on`: advance 3 days 1 minute, `agents.run_due`; the listening job is `done` with reason `"no reply"`; the run is `done`.
  - `test_replies_zero_never_listens` (old agents unchanged): no `listening` row, run done as today.
  - `test_a_sent_draft_starts_listening`: approve-each; `send_draft` then a `listening` row exists.
  - `test_a_turned_off_agent_stops_listening_without_claude` (Review Focus 3): `turn_off`, then `run_due`; listening row `skipped`, `w.sdk.calls` unchanged.
  - `test_each_reply_turn_has_its_own_outbox_key` (Review Focus 4): `engine._send(..., turn=1)` and `turn=2` both queue; two outbox rows.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** `_close` gains `listen: Mapping | None = None`; when a send succeeded and `_listen` returned an id, the run is not resumed (it stays parked). `_sweep` closes `listening` rows with `listen_until < now` as `done`/`"no reply"` and resumes the run; the "automation stopped" sweep already covers `listening` once it is in `OPEN`. `engine._advance` line 149 uses `agents.OPEN`. `_write` and `send_draft` pass `turn=job["turn"]` to `engine._send`.
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_agents.py tests/test_automations.py -q`. Expected: all pass.
- [ ] **Step 5: Stage.** Message: `feat(agents): listen for a reply after each message`.

### Task 4: Waking on a text or email reply

**Files:**
- Modify: `src/gambit/automations/agents.py` (new `on_inbound`, `on_opt_out`)
- Modify: `src/gambit/messaging/sms.py:57-65` (call sites; "opt out" phrase), `src/gambit/messaging/email_inbound.py:111` (call site; not line 264, a member's manual match)
- Test: `tests/test_agent_skills.py`

**Interfaces:**
- Consumes: Task 3 `OPEN`, listening rows.
- Produces: `agents.on_inbound(conn, client_id: int, contact_id: int, channel: str, now: str) -> int | None` (flips the newest `listening` row for this client and contact to `queued`, `turn + 1`, `channel_in = channel`; if a `draft` row with `turn > 0` exists for that contact, closes it `skipped`/`"they wrote again"` without resuming and queues a new job for the same run and step with `turn` unchanged; returns the job id or None; only for `channel in ("sms", "email")`); `agents.on_opt_out(conn, client_id, contact_id, now) -> None` (closes the contact's open agent jobs `skipped`/`"they opted out"` and stops their runs).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_text_reply_wakes_the_agent`: listening job, `text_in(w, "How much is it?")` (helper as `tests/test_ai_replies.py:101`), job `queued`, `turn == 1`, `channel_in == "sms"`.
  - `test_an_email_reply_wakes_the_agent`: via `email_inbound` storing path at line 111 (use the helper the email inbound tests use).
  - `test_two_quick_replies_are_one_job`.
  - `test_a_chat_message_does_not_wake_the_agent`.
  - `test_only_the_newest_listening_agent_wakes` (Review Focus 1): two flows enrolled for the same contact in turn; the first listening row is `done`/`"another agent took over"` when the second starts listening; a reply queues only the second.
  - `test_a_reply_while_a_reply_draft_waits_replaces_the_draft` (Review Focus 2).
  - `test_stop_closes_listening_and_stops_the_run`, and `@pytest.mark.parametrize("body", ["STOP", "opt out", "Opt-Out"])` all record `opted_out` (FCC words; `_word` alone misses "opt out").
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** In `sms._store_inbound`: compute `phrase = re.sub(r"[^A-Z]", "", body.upper())` for bodies of at most 3 words and treat `phrase == "OPTOUT"` as a STOP word too; STOP branch calls `agents.on_opt_out`; the non-STOP signed branch calls `agents.on_inbound(conn, n["client_id"], contact, "sms", rt.msg.now())` before `ai_replies.queue_job`. `email_inbound` line 111 calls `agents.on_inbound(..., "email", ctx.msg.now())` after `record_inbound`. Lazy import (`from gambit.automations import agents`) as `engine.py` does.
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_ai_replies.py tests/test_messaging*.py -q`. Expected: all pass.
- [ ] **Step 5: Stage.** Message: `feat(agents): a customer's text or email reply wakes the listening agent`.

### Task 5: Widened schema, sales guide, turn context, action checks

**Files:**
- Modify: `src/gambit/automations/agents.py` (`schema`, `system_prompt`, `_content`, `_trigger_lines`, new `Actions`, `_check_actions`)
- Test: `tests/test_agent_skills.py`

**Interfaces:**
- Produces: `LABELS = ("Interested", "Not interested", "Has a question", "Wants a call")`; `@dataclass(frozen=True) class Actions: label: str = ""; deal: str = ""; hand_over: bool = False; hand_over_reason: str = ""; no_contact: bool = False`; `_check_actions(raw: Any) -> Actions` (unknown label or deal becomes `""`; reason one line, at most 120 characters); `schema()` requires all nine keys of spec §3 with `label` and `deal` as JSON `enum`s; `_content(..., turn: int, replies: int, stage: str, next_stage: str)`.

- [ ] **Step 1: Write the failing tests:** `test_schema_has_the_actions_with_fixed_lists` (enums equal `[""] + list(LABELS)` and `["", "next", "lost"]`, `additionalProperties` false); `test_unknown_label_or_deal_is_dropped` (`_check_actions({"label": "VIP", "deal": "won"}) == Actions()`); `test_the_prompt_has_the_sales_guide_and_honesty` (system prompt contains "one goal", "Is it the total, or the timing?", "automated assistant", "Never claim to be a person"; contains neither "Belfort" nor "Straight Line"); `test_a_reply_turn_tells_claude_the_turn_and_the_stages` (content has "This is reply 1 of 3", "Their deal's stage: Quote sent", "Next stage: " and the label list; no email or phone of the contact).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** `system_prompt()` keeps every existing rule and adds the ten points of spec §8 as a "How to write" list, in the spec's words (the spec fixes that copy). `written()` in the tests' helper gains the five new keys with empty defaults.
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_agents.py -q`. Expected: all pass (existing tests' fake answers lack the new keys: `_check_actions` must treat missing keys as empty).
- [ ] **Step 5: Stage.** Message: `feat(agents): actions in the answer schema and the sales guide`.

### Task 6: Apply the actions (send by itself), channel choice, turn limit, member wrote

**Files:**
- Modify: `src/gambit/automations/agents.py` (`_write`, new `_apply`, `_hand_over`, `_reply_channel`)
- Test: `tests/test_agent_skills.py`

**Interfaces:**
- Consumes: Task 5 `Actions`; Task 3 `_listen`; `ai_replies._member_wrote(conn, conversation_id, now) -> bool`; `crm._write_consent(conn, batch, actor, agency_id, client_id, contact_id, channel, status, source, note)` (as `sms.py:60`).
- Produces: `AGENT = Actor("system", "agent")`-style actor for activity (use `str(...)` like Sol's `SOL`); `_apply(conn, msg, job, run, actions: Actions, now: str) -> list[str]` (notes for the run); `_hand_over(conn, msg, job, reason: str, now: str) -> None` (no send; conversation `unread = MAX(unread, 1)`; `ai_reply_quiet` upsert for 24 hours as `ai_replies._handover` does; activity `action="agent.handover"`, summary `"Agent handed this over: {reason}"`; job `skipped` with the reason; run `stopped`, note `"handed over: {reason}"`).

- [ ] **Step 1: Write the failing tests:**
  - `test_label_is_added_and_the_other_agent_labels_removed` (tag created on first use, case-insensitive reuse of an existing "interested" tag).
  - `test_deal_next_moves_to_the_next_open_stage_only` (from "Contacted" to "Quote sent"; from "Quote sent" (last open) stays; no `workflow_runs` started by the move).
  - `test_deal_lost_moves_to_lost_and_never_won`.
  - `test_no_deal_is_ignored_with_a_note_and_the_message_goes` (Review Focus 5).
  - `test_hand_over_sends_nothing_keeps_sol_quiet_and_stops_the_run`.
  - `test_no_contact_opts_out_of_text_and_email_and_sends_nothing`.
  - `test_not_interested_sends_the_close_and_does_not_listen`.
  - `test_the_fourth_reply_hands_over_without_claude`.
  - `test_a_member_wrote_in_the_last_day_hands_over_without_claude`.
  - `test_answers_on_the_channel_they_wrote_on_else_its_own_else_hands_over`.
  - `test_every_action_writes_an_activity_row_and_no_message_text_is_logged` (`caplog` has no message words).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** In `_write`, before Claude: turn above `step["replies"]` → `_hand_over(..., "the agent wrote 3 replies")`; `_member_wrote` → `_hand_over(..., "a person is talking with them")`; channel by `_reply_channel(conn, msg, job, contact) -> str | None` (channel_in if `send_problem` is empty, else `job["channel"]`, else None → hand over `"could not answer on any channel"`), stored on the job. After Claude: `hand_over` or `no_contact` win over the message; otherwise send, then `_apply`, then `_listen` unless the label is `"Not interested"` or the deal is `"lost"`. Deal lookup as `engine.py:221-233`, but stage chosen by position among `kind == 'open'` stages after the current one, or the pipeline's `kind == 'lost'` stage. Activity summaries exactly: `"Agent labelled {label}"`, `"Agent moved the deal to {stage}"`, `"Agent recorded an opt out (text and email)"`.
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_agents.py tests/test_ai_replies.py -q`. Expected: all pass.
- [ ] **Step 5: Stage.** Message: `feat(agents): labels, deal moves, hand over and opt outs from the agent's answer`.

### Task 7: Approve each: actions on the draft, Send applies, Skip hands over

**Files:**
- Modify: `src/gambit/automations/agents.py` (`_write` draft path, `drafts`, `send_draft`, `skip_draft`)
- Modify: the draft card templates that render `agents.drafts` output (conversation page and `ai_agents.html`; find by `expires_at`)
- Test: `tests/test_agent_skills.py`, `tests/test_agents_web.py`

**Interfaces:**
- Produces: `agent_jobs.actions` holds `{"label": str, "deal": str, "deal_stage": str}` (checked; `deal_stage` is the stage name for display); `drafts()` rows gain `actions: dict` and `turn: int`.

- [ ] **Step 1: Write the failing tests:** `test_a_reply_draft_shows_its_actions` (drafts row `actions == {"label": "Not interested", "deal": "lost", "deal_stage": "Lost"}`); `test_send_applies_the_message_and_the_actions`; `test_skip_on_a_reply_draft_hands_over` (run `stopped`, note contains "a member skipped the agent's reply", Sol quiet row exists); `test_skip_on_a_first_message_draft_moves_the_run_on_as_before`; `test_hand_over_never_waits_for_approval`; web test: the draft card shows "Label: Not interested · Move deal to Lost".
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** per spec §5. Card line copy exactly `Label: {label}` and `Move deal to {deal_stage}`, joined by ` · `, shown only when present.
- [ ] **Step 4: Run** `python -m pytest tests/test_agent_skills.py tests/test_agents.py tests/test_agents_web.py tests/test_ui_agents.py -q`. Expected: all pass.
- [ ] **Step 5: Stage.** Message: `feat(agents): drafts carry the agent's label and deal move`.

### Task 8: Sol keeps quiet on texts; chat note; agent page count; brain notes

**Files:**
- Modify: `src/gambit/messaging/ai_replies.py:183-203` (`queue_job`)
- Modify: `src/gambit/automations/agents.py` (`agents()` adds `handed_over_this_month`), the agents list template(s), the chat widget template (find under `src/gambit/web/templates` by the chat widget's form)
- Modify: `docs/brain/03 Status.md` (CURRENT line, under 10 lines), `docs/brain/00 Overview.md` only if it lists agent abilities
- Test: `tests/test_agent_skills.py`, `tests/test_ai_replies.py`

**Interfaces:**
- Consumes: `agents.OPEN`.

- [ ] **Step 1: Write the failing tests:** `test_sol_queues_no_text_job_while_an_agent_holds_the_contact`; `test_sol_still_answers_chat_while_an_agent_listens`; `test_sol_is_back_after_listening_ends`; `test_agents_list_counts_handed_over_this_month`; web test: the chat widget page contains "Replies may come from an automated assistant" (skip adding if a note with that meaning already exists; then assert the existing words).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** In `queue_job`, when `channel == "sms"` and an `agent_jobs` row with status in `agents.OPEN` exists for the conversation's `client_id` and `contact_id`, return None. Agents list label exactly "Handed over this month".
- [ ] **Step 4: Run the full suite** `python -m pytest -q`. Expected: all pass, the same skips as before.
- [ ] **Step 5: Stage** with the brain notes. Message: `feat(agents): Sol stays quiet while an agent holds a text conversation`.

---

## After the last task
- Whole-branch review against the spec (spec §1 to §11 each map to a task: §1 T2-T3, §2 T4, §3 T5, §4 T6, §5 T7, §6 T6, §7 T8, §8 T5, §9 T5/T8, §10 T6-T8, §11 T1).
- Browser check at 1280 and 375 of the agent form checkbox and a draft card with actions (demo messaging, synthetic data).
- Nothing is deployed: release follows `docs/handoff/client-readiness.md` and needs the owner's yes.
