# Overnight end to end: Outreach Pro, UI 3f and 4, Solwise and agency joined, Agents, value review (paste the prompt below into a new session)

Written 2026-11-26. The owner continues on another Claude account and wants every stage built, reviewed, released and
checked by morning, without waiting for them.

---

## The prompt (copy everything between the two lines into a new Claude Code session in `C:\Users\ajorg\Solwise V4`)

---

You are running an overnight build of Solwise (code name Gambit, a Flask app; `python -m pytest -q` runs the tests).
The owner is asleep. Work through every stage below **end to end, in order**, without asking questions. Where the owner
would normally decide, make the call that best serves the goal, write it as a `Ruling:` line in that stage's ledger,
and keep going. The owner reads the rulings in the morning.

**The owner's goal, in their words:** "I want to wake up with a new, revamped search system and a better UI connecting
Solwise to the agency part. Better functionality with the agents (agents need to be their own thing), an overall
evaluation on how to increase the value of the product, and finally a fix on making the evaluation skyrocket." Also:
"I wouldn't pay $100 a month for this, and I want to charge $300. Do better." Reference for the feel they want:
pindrop.host.

### Standing authorization (owner, 2026-11-26)

The owner asked for this to go "end to end overnight". For the stages below, you are authorized to: create branches,
commit, push to `origin` (aJorge2002/Solwise-V1) and `backup`, open pull requests, merge them into `main` (merge
commit, keep the branch), and deploy to solwise.org. Each deploy only through the gate in "Releasing a stage". This
authorization covers only this overnight run and these stages. It does not cover: changing server secrets or `.env`
values, deleting data, Stripe, Twilio, Google Cloud, DNS or Cloudflare settings, or anything with a card or a payment.

### Read first (only these, then only what each task needs)

1. `CLAUDE.md`, `HANDOFF.md` (working rules), `docs/brain/00 Overview.md`, `docs/brain/03 Status.md` (top lines),
   `docs/brain/01 Architecture Rules.md`, `docs/brain/02 Decisions.md` (last 20 lines).
2. This file, all of it.
3. For each stage, its own inputs (named in the stage).

### How to work (cost and speed, from the last phases)

- Do the work yourself (superpowers:executing-plans). No subagent per task. Exactly **one** independent review per
  stage (a fresh subagent on the most capable model), then **one** fix pass, each fix with a failing test first.
- TDD: a failing test, then the code. Tests only in pytest with fakes. **Never** run `python run.py` or any app or store
  code outside pytest: it writes to the real data folder. No live Claude, Google or Gmail calls in tests.
- Full suite at most twice per stage (after the build, after the fix pass), run **alone**, with the shard runner:
  `python "C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\run_shards.py" <out dir in your scratchpad> 6`
  from the stage's checkout. Never edit source files while it runs.
- Long inline Python in bash heredocs fails to parse on this machine: write scripts to the scratchpad with the Write
  tool and run them.
- Page copy: plain words, no dashes of any kind in user facing text, US English, USD.
- No new dependency. Keep every route, endpoint name and permission unless a stage says otherwise; new agency endpoints
  must join their module's `ENDPOINTS` tuple, or they answer 404.
- Check usage with `mcp__ccd_session_mgmt__get_usage` at the start of each stage. **At 90% of the 5 hour or weekly
  limit:** finish the task in hand, commit it on its branch (no deploy of a half stage), and write the next copy and
  paste prompt in `docs/handoff/2026-11-27-overnight-continue.md` saying exactly which stage and task is next. Then stop.
- Replies short; one checklist at the end of each stage message.

### Releasing a stage (the gate; every stage that changes the app)

1. Full suite green (shard runner), one review done, its Critical and Important findings fixed, full suite green again.
2. Commit on the stage branch, push to `origin` and `backup`, open a PR to `main`, merge it (merge commit).
3. Back up the server, then deploy the merge commit:
   - `ssh -i ~/.ssh/lightsail-oregon.pem ubuntu@35.92.67.206`
   - `cd /opt/solwise/deploy && sudo docker compose exec -T app python -m gambit.backup create --keep 14`
   - on the PC: `git archive --format=tar.gz -o <scratchpad>/solwise-code.tar.gz <merge commit>`, `scp` it to
     `/tmp/solwise-code.tar.gz`
   - on the server: `sudo tar -xzf /tmp/solwise-code.tar.gz -C /opt/solwise`, then
     `cd /opt/solwise/deploy && sudo docker compose up -d --build`
4. Health check: `docker compose ps` healthy; inside the container `http://127.0.0.1:5000/healthz` 200, `/`, `/login`,
   `/signup` 200, `/agency`, `/app`, `/work/outreach` 302; `https://solwise.org/healthz` 200 from the PC; app logs since
   the restart have no error, exception or traceback; any database migration reports its new version.
5. **If the health check fails:** restore the backup just made (`python -m gambit.backup restore <file>` inside the
   container, see `docs/deploy-lightsail.md`), redeploy the previous merge commit, confirm health, write what happened in
   the status line, and do **not** deploy any later stage tonight. Keep building later stages on their branches.
6. Add one status line to the top of `docs/brain/03 Status.md` (RELEASED, commit, backup file, checks, what was not
   checked) and the stage's decisions to `docs/brain/02 Decisions.md`, each under 10 lines. Commit them with the stage.

---

### Stage 1. Outreach Pro (the revamped search system)

- **Design (approved by the owner, 2026-11-26):** `docs/superpowers/specs/2026-11-26-outreach-pro-design.md`. Read
  all of it. It is not committed yet: commit it as the first commit of this stage.
- **Today's code:** `src/gambit/outreach/` (`runs.py` run loop and lead counting, `needs.py` free gap checks,
  `claude_client.py` search and lookups, `details.py` cited phone and address checks, `sources.py` map and dedupe,
  `qualify.py` rules), `src/gambit/web/outreach_routes.py`, `templates/work_outreach_run.html`. Live as `49809bb`
  (PR aJorge2002/Solwise-V1#8).
- **Branch:** `feat/outreach-pro` from `main`.
- Write the plan first: `docs/superpowers/plans/2026-11-26-outreach-pro.md` (superpowers:writing-plans).
- Build all six parts of the design: 25 mile area, trade by trade search, the cited research brief per lead, email plus
  call opener plus text for every lead (recipients: own site or a cited listing, owner's ruling), the new run page on
  `ui.css`, and the Google listings add on **off** until `GAMBIT_GOOGLE_PLACES_KEY` is set (do not set it).
- Quality bar for drafts: write three sample drafts from fixture briefs in the plan and hold the prompt to them: one
  specific opener from the brief, one proof point, one small ask, 60 to 110 words, nothing a template would say.
- Rule exceptions to date in `01 Architecture Rules.md`: the 25 mile area, listing emails, and (dormant) the Google host.
- The live per run cap on the server is `GAMBIT_OUTREACH_RUN_MAX_USD=3.00`; do not change it. The code's per lead
  rule ($0.30 a lead, up to $6) stays.
- Release (gate above).

### Stage 2. UI revamp phase 3f (finish phase 3)

- **Inputs:** `docs/handoff/2026-11-25-ui-revamp-phase3f-continue.md` (its rules, lessons and state hold, except that
  this file's standing authorization replaces its "ask the owner" steps), spec
  `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` sections 16 (3f row), 10, 13, 14.
- **Checkout:** worktree `C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase3`, branch `ui-revamp/phase3`. First
  merge `main` into it (Stage 1 changed outreach templates; resolve in favor of Stage 1 for outreach files).
- Build 3f exactly as that handoff says (plan, build, suite, one review, one fix pass, suite). Release.

### Stage 3. UI revamp phase 4 (the client phone app)

- **Inputs:** spec section 16 (phase 4 row), section 9 (the narrow `draft.decide` permission, including the one named
  `CLIENT_ALLOWED` change in `tests/test_crm_access.py`), path 8 in section 12.
- **Branch:** `ui-revamp/phase4` from `main` after Stage 2's merge.
- Plan in `docs/superpowers/plans/2026-11-26-ui-revamp-phase4.md`. Build: `draft.decide`, `drafts.py`,
  `client_app_draft`, `send_draft` return value, Messages tab, Home, Jobs; delete `phone_app.css`. Release.

### Stage 4. One product: Solwise and the agency part joined

The app has two halves with two frames: the Solwise workspace (left sidebar: Overview, Explore, Reports, Assistant,
Plans, Tasks, Calendar, Outreach) and the agency part (the new `ui.css` frame: Today, clients, Set up, More). The owner
wants them to feel like one product.

- Brainstorm alone (superpowers:brainstorming, answering its questions yourself from the owner's goal and the code):
  how a user moves from finding a lead (Explore, Outreach) to winning it (a client in the agency part) and serving it.
  Write a short design `docs/superpowers/specs/2026-11-26-one-product-design.md` with `Ruling:` lines for every call.
- Must include: one frame for both halves on `ui.css` (the workspace pages move onto it; drop their old sheets where
  safe), one navigation, and a "Won, make them a client" step from an Outreach lead or an Explore result that creates
  the client with what Solwise already knows (name, phone, address, website, the research brief) in one click, with a
  confirm.
- Branch `feat/one-product`. Plan, build, review, release.

### Stage 5. Agents are their own thing

Today agents live inside each client's Set up (`AI agents` page, six job cards, `agent_jobs` in crm.db v13).

- Brainstorm alone, short design `docs/superpowers/specs/2026-11-26-agents-hub-design.md` with `Ruling:` lines.
- Must include: a top level **Agents** section in the main navigation (agency wide): every agent across clients, its
  status, what it did this week (drafts, sends, cost), Turn off and Turn on, and its drafts to approve; an agent page
  (what it does, its prompt, its rules, its runs, its cost); **Make an agent** once and give it to one or more clients;
  agent templates (the six job cards become templates, plus the Outreach research agent from Stage 1 shown as an
  agent). Keep every existing agent rule: approve each by default, `turn_off`, the AI ledger and rebilling,
  `GAMBIT_AI_AGENTS` gating, no new sending path.
- Branch `feat/agents-hub`. Plan, build, review, release.

### Stage 6. Value evaluation

- Write `docs/evaluations/2026-11-26-product-value.md`: what an agency owner paying $300 a month expects, scored area by
  area (search and outreach, answering, calendar, customers, money, agents, white label, setup time, look and feel),
  1 to 10 each with the reason, against what agencies use today (research GoHighLevel, Pindrop, and two others on the
  web; cite sources). Then the 10 changes that would raise the value most, each with its effort (hours) and why.
- No release needed (a document). Commit it on `main` through a small PR.

### Stage 7. Make the evaluation jump

- Take the top changes from Stage 6 that fit the time left (aim for three to five; at least one must be visible on the
  first screen after sign in). Short design with `Ruling:` lines, plan, build, review, release, as one stage
  (`feat/value-lift`). Rescore the evaluation after it ships and add the new scores to the document.

### When everything is done (or the usage limit stops you)

- Write `docs/handoff/2026-11-27-morning-report.md` for the owner: per stage, what shipped (PR, merge commit, backup,
  health), what was not checked, every `Ruling:` you made (grouped by stage), what to try first while signed in (the
  10 lead run for "AI receptionist", contractors and trades, 33418), and what is left.
- Update `CLAUDE.md`'s Handoff line to point at that report.

---

## Notes for the owner (not part of the prompt)

- The prompt gives the overnight session your OK to commit, push, merge and deploy each stage, with a backup first and
  a rollback if the health check fails. It never touches secrets, payments, DNS or Google Cloud.
- Seven stages is a lot for one night. If it hits the usage limit, it stops cleanly and leaves a continue prompt in
  `docs/handoff/2026-11-27-overnight-continue.md`; paste that next.
- "UI part 4" is read as: finish phase 3f (not built yet), then spec phase 4 (the client phone app).
- Nothing was tried live while signed in; it cannot sign in for you. Try the 33418 run first thing.
