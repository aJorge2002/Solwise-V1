# Finish UI revamp phase 3 (paste this into a new session)

You are finishing phase 3 of the Solwise UI revamp (code name Gambit, a Flask app). The owner said: "finish 3 end-to-end".
Phase 3 ships in parts 3a to 3f (spec section 16). 3a is live and merged. 3b is built but not finished. You finish 3b,
then build 3c, 3d, 3e and 3f.

## The owner's priority: faster and cheaper
- **Do the work yourself** (superpowers:executing-plans). No subagent per task. No per-task reviewer.
- **Reviews:** exactly one independent review per part (3b, 3c, ...), on the most capable model, then one fix pass. Fix
  the findings yourself, each with a failing test first. No second review round unless something Critical turns up.
- **Full suite:** at most twice per part (after the build, and after the fix pass). Never run it while files are being
  edited; a run during edits gives false failures. While working, run only the focused test files.
- **Reading:** read only what each task needs. Do not re-read the whole spec.
- **Replies:** short. One checklist at the end.
- **Usage:** check it with `mcp__ccd_session_mgmt__get_usage`. At 95% of the 5-hour or weekly limit, stop and write a
  new copy-and-paste prompt like this one, in `docs/handoff/`.

## Owner rules (binding)
- Never commit, stage (git add), push, stash, merge or deploy without the owner's OK in this session. When a part is
  done, ask once: commit and deploy. Then ask: push, PR and merge.
- Never run `python run.py` or any app or store code outside pytest (it touches the real data folder). Tests only in
  pytest, with fakes.
- TDD: a failing test first, then code.
- Page copy: plain words, no dashes, US English, USD.
- No new dependency. Keep every route, endpoint name and permission. New endpoints are only the ones spec 5 names.
- R20: a test outside the revamp that asserts old page copy may change only its words, with a ledger line naming the
  test and the old and new words. Route, status, permission and data assertions never change. The only exception is
  phase 4's `CLIENT_ALLOWED`.
- End every reply with a short checklist.

## Where everything is
- **Worktree:** `C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase3`, branch `ui-revamp/phase3`, based on main `9c710cf`.
  It is uncommitted. 3b to 3f all go on this one branch; commit and deploy after each part, with the owner's OK.
- **Spec:** `docs/superpowers/specs/2026-11-24-ui-revamp-design.md`. Per part:
  - 3b: section 8.7.
  - 3c: sections 8.8 and 8.12 (Email a list confirm and Stop sending; `campaigns.stop` is described in section 10).
  - 3d: section 8.9 (billing, Send now, invoice confirm, agency Money).
  - 3e: section 8.11 (AI agents: Start, on and off, `turn_off`) and the Set up pages (messaging, booking, forms, chat,
    Sol answers, brand).
  - 3f: section 16's row (automations, account templates, templates, activity, approvals, agents, usage, health, plans,
    rebilling, start). At the end of 3f:
    - the agency layout stops loading `product.css`, `workspace.css` and `agency.css`;
    - delete `agency.css`;
    - remove the inline styles in `unmatched_email.html`;
    - the legacy class pin must be empty apart from what `_layout.html` itself still needs (then none).
  - Also read: section 10 (inputs and errors), 13 (main choice counts), 14 (scans).
- **3b plan:** `docs/superpowers/plans/2026-11-25-ui-revamp-phase3b.md` in the worktree. Write a short plan per later
  part in the same folder.
- **Ledger:** `.superpowers/sdd/2026-11-25-ui-revamp-phase3/progress.md` in the worktree. Read it first. Add a
  `Ruling:` line for every decision.
- **Earlier ledgers and rulings** (still binding):
  - phase 2: `.worktrees/ui-revamp-phase2/.superpowers/sdd/2026-11-25-ui-revamp-phase2/progress.md`
  - phase 3a: `.worktrees/ui-revamp-phase3a/.superpowers/sdd/2026-11-25-ui-revamp-phase3a/progress.md`
- **Reviews:** `.agents/tasks/solwise-ui-revamp/phase2-review.md` and `phase3a-review.md`. Each has deferred Minor items.

## Lessons from 3a (do these, they cost time before)
- **New agency endpoints:** each must be added to its module's `ENDPOINTS` tuple (`messaging_routes.py`,
  `capture_pages.py`, and so on). Without it, `app.require_sign_in` never loads `g.user`, and the route answers 404 for
  everyone.
- **Link colors:** `product.css` has `body.app a { color: var(--accent) }` with specificity (0,1,2). Any `ui-` link rule
  needs to be scoped as `.ui-agency ...` to win. The 3a CSS tests show the pattern.
- **CSS selector scan:** the scan in `test_ui_css.py` allows only `.ui-` led selectors. Bare tags are allowed only as
  later compounds from a short list (`a`, `p`, `span`, `li`, ...). Use `[aria-current="page"]` and `> *`, not `a[...]`
  or `label`.
- **Choice counting:** `ClickPath` counts `ui-filters`, `ui-list` and `ui-times` as one choice each. Use those for
  filter links, rows and time buttons.
- **Same words twice:** when a page has two buttons with the same words, scope with `ClickPath.submit(..., within="#id")`.
- **Refused POSTs:** a refused POST that the spec says is rendered (200) must catch `Invalid` in the route. The
  `guarded` wrapper otherwise redirects (302). Check that no older test asserts a 302 first; if one does, R20 forbids
  changing it. In that case keep the 302 and keep the typed words in server memory, as `_TYPED` does in
  `messaging_routes.py`.
- **Shell:** long inline Python in bash heredocs sometimes fails to parse. Write a script file in the scratchpad and
  run it instead.

## State at handoff (2026-11-25)
- 3a is live on solwise.org (`a984ae5`) and merged into main.
- 3b is built in the worktree (uncommitted). Done:
  - 3b.1: `_reply_state` counts only `source = 'booking'` appointments; `send_confirmation(customer_acted=)` returns
    the channel; `_confirm` passes who acted.
  - 3b.2: `Capture.member_free_times`, `Capture.book_for`, and `_insert_booking`, which `book` shares.
  - 3b.3: route `agency_book` and template `book.html`.
  - 3b.4: `appointments.html` (Today, Tomorrow, Later, the Book a time card) and `appointment.html`, restyled.
  - Tests: `tests/test_ui_calendar.py`. The three templates are in `MIGRATED` and in the legacy-free scan.
- 3b, still to do:
  - Task 3b.5: click path 2b (Home > Calendar > a time button: 2 presses), and check path 2a's words.
  - Screens: copy `.agents/tasks/solwise-ui-revamp/capture/test_capture_after_phase3a.py`, point `REPO` at
    `.worktrees/ui-revamp-phase3`, then run `capture/shoot.ps1` for Calendar and Book a time.
  - Then: the full suite, one review, one fix pass, the full suite again, the status line, and the owner's OK.
- **Full suite on the 3b tree (after 3b.4, nothing editing):** 6,619 passed, 1 skipped, no failures (`full-3b.txt` in
  the ledger folder). This counts as the first of the two full runs for 3b.

## How each part ends
1. Run the full suite. Write a review package (git diff from the branch base, untracked files included). To include
   untracked files without touching the real index, use a temporary index file with a literal path:
   `GIT_INDEX_FILE=<literal path> sh -c 'git read-tree HEAD && git add -A . && git write-tree'`. A bare `rm` on an
   index path is blocked by a safety check.
2. Run one independent review on the most capable model. It writes to `.agents/tasks/solwise-ui-revamp/phase3X-review.md`.
3. Do one fix pass, with RED then GREEN for each fix. Run the full suite again. Add a line to `docs/brain/03 Status.md`
   (under 10 lines).
4. Ask the owner once to commit and deploy.
5. Deploy with the pre-deploy gate (the same commands as 3a used):
   - `ssh -i ~/.ssh/lightsail-oregon.pem ubuntu@35.92.67.206`
   - `cd /opt/solwise/deploy && sudo docker compose exec -T app python -m gambit.backup create --keep 14`
   - on the PC: `git archive` the commit, then `scp` it to `/tmp`
   - on the server: `sudo tar -xzf /tmp/solwise-code.tar.gz -C /opt/solwise`, then `sudo docker compose up -d --build`
   - check: `docker compose ps` shows healthy, the logs have no errors, `/healthz` answers 200, and the agency pages
     answer 302 to sign in.
6. Ask once: push, PR to `aJorge2002/Solwise-V1` main, and merge. Then fast-forward local main.
