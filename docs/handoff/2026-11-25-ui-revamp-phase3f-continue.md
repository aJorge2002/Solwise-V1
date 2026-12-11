# Finish UI revamp phase 3f (paste this into a new session)

You are finishing phase 3 of the Solwise UI revamp (code name Gambit, a Flask app). The owner said: "finish 3 end-to-end".
Phase 3 ships in parts 3a to 3f (spec section 16). 3a to 3e are live and merged. You build 3f.

## The owner's priority: faster and cheaper
- **Do the work yourself** (superpowers:executing-plans). No subagent per task. No per-task reviewer.
- **Reviews:** exactly one independent review per part, on the most capable model, then one fix pass. Fix the
  findings yourself, each with a failing test first. No second review round unless something Critical turns up.
- **Full suite:** at most twice per part (after the build, and after the fix pass). Run it ALONE: never beside a review
  agent or the screenshot captures (overlapped runs took 26 to 33 minutes against 11 to 15 alone). Use the shard
  runner: from the worktree, `python "C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\run_shards.py"
  <out dir in the scratchpad> 6` (standard library; it matched the plain suite exactly). Never edit source files while
  it runs; test files may be written (they are collected at the start).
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
  test and the old and new words. Route, status, permission and data assertions never change.
- End every reply with a short checklist.

## Where everything is
- **Worktree:** `C:\Users\ajorg\Solwise V4\.worktrees\ui-revamp-phase3`, branch `ui-revamp/phase3`. 3b to 3e are
  committed there and merged to main (PRs aJorge2002/Solwise-V1#4 to #7). Last commit `e46eec0` (3e).
- **Spec:** `docs/superpowers/specs/2026-11-24-ui-revamp-design.md`. 3f: section 16's row (automations, account
  templates, templates, activity, approvals, agents, usage, health, plans, rebilling, start). At the end of 3f:
  the agency layout stops loading `product.css`, `workspace.css` and `agency.css`; delete `agency.css`; remove the
  inline styles in `unmatched_email.html`; the legacy class pin must be empty apart from what `_layout.html` itself
  still needs (then none); at most 5 main choices per page. Also read sections 10, 13 and 14.
- **Plans:** one short plan per part in `docs/superpowers/plans/` (3b, 3c, 3d written; write 3e if missing, then 3f).
- **Ledger:** `.superpowers/sdd/2026-11-25-ui-revamp-phase3/progress.md` in the worktree. Read it first. Add a
  `Ruling:` line for every decision.
- **Reviews:** `.agents/tasks/solwise-ui-revamp/phase3b-review.md` to `phase3d-review.md` (deferred Minors listed in
  the ledger as `Final: minor (deferred)`).
- **Mocks** of 3d to 3f: https://claude.ai/artifact/9zjV4niWxMjYw3Y754UJQX (private to the owner).

## Lessons (these cost time before)
- New agency endpoints must join their module's `ENDPOINTS` tuple, or the route answers 404 for everyone.
- `product.css` has `body.app a` (0,1,2) and `body.app input[type=text]` (0,2,2): scope ui rules as `.ui-agency ...`
  to win (see `.ui-agency .ui-field[class]`).
- The CSS selector scan allows only `.ui-` led selectors; later compounds from a short list (`summary`,
  `summary::after`, `a`, `p`, `span`, `li`, ...).
- The template dash scan reads string arguments in `{{ }}` calls: `extra="ui-row-action"` or `row_id="send-" ~ id`
  fail it. Write such forms as plain markup, and ids without dashes.
- The inline style scan reads `style="` even inside `<code>` text: write `style=&quot;...&quot;`.
- `ClickPath` skips the top bar: use `link("Set up", within="frame")`. Two buttons with the same words: scope with
  `within="#id"` (job rows carry `id="job<key>"`, Set up steps `id="step<key>"`).
- A form whose first submit button is a choice (times, Yes, send) needs a disabled hidden default button first, or
  Enter submits it (3b I1, 3c I1). The pattern is in `appointments.html` and `email_list.html`.
- The app class pin in `tests/test_ui_links.py` (`app_css_classes_in_agency_templates`) may only shrink: remove a
  class from it when no agency template uses it any more.
- Long inline Python in bash heredocs can fail to parse: write a script file in the scratchpad, or use the Write tool.

## State at handoff (2026-11-25, evening)
- 3a to 3e are live on solwise.org and merged to main (3e: `e46eec0`, PR aJorge2002/Solwise-V1#7, merge `06a0607`).
- The worktree is clean apart from the 3e status line edits in `docs/brain/03 Status.md` (uncommitted; commit them
  with 3f). Start 3f on the same branch `ui-revamp/phase3`.
- 3f is not started. Write `docs/superpowers/plans/2026-11-25-ui-revamp-phase3f.md` first, then build, the full suite
  alone (shard runner), one review (package from `e46eec0`, untracked files included, with a temporary index:
  `GIT_INDEX_FILE=<literal path> sh -c 'git read-tree HEAD && git add -A . && git write-tree'`), one fix pass, the
  second full suite, the status line, then ask the owner to commit and deploy.
- Deploy (pre-deploy gate, as 3b to 3d):
  - `ssh -i ~/.ssh/lightsail-oregon.pem ubuntu@35.92.67.206`
  - `cd /opt/solwise/deploy && sudo docker compose exec -T app python -m gambit.backup create --keep 14`
  - on the PC: `git archive --format=tar.gz` the commit, `scp` it to `/tmp/solwise-code.tar.gz`
  - on the server: `sudo tar -xzf /tmp/solwise-code.tar.gz -C /opt/solwise`, then `sudo docker compose up -d --build`
  - check: `docker compose ps` healthy; `http://127.0.0.1:5000/healthz` (port 5000 inside the container) answers 200;
    agency pages answer 302; the logs have no errors.
- After the deploy, ask once: push, PR to `aJorge2002/Solwise-V1` main, merge (merge commit, keep the branch), then
  fast-forward local main.
