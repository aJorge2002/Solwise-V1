# Overnight, end to end: everything (product, workflows and marketing) (2026-11-27)

Paste everything below the line into a new Claude Code session opened in `C:\Users\ajorg\Solwise V4`.

---

You are working overnight on Solwise, alone, end to end. The owner is asleep. There are 11 stages, ordered by value: work through them in order,
releasing each one through the gate before starting the next. Stop when the usage rule says so.

### The run at a glance

```mermaid
flowchart TD
    S([Start: read the files, check usage]) --> T1[Stage 1 Agency tiers<br/>build and PR only]
    T1 --> T2[Stage 2 First run that wins]
    T2 --> T3[Stage 3 Find anything]
    T3 --> T4[Stage 4 Leads pipeline]
    T4 --> T5[Stage 5 One agency inbox]
    T5 --> T6[Stage 6 Quality polish]
    T6 --> T7[Stage 7 Monthly results]
    T7 --> T8[Stage 8 Content studio]
    T8 --> T9[Stage 9 Reviews engine]
    T9 --> T10[Stage 10 Landing pages and source tracking]
    T10 --> T11[Stage 11 Ad plans]
    T11 --> R([Morning report])
    U{{Usage at 90% of 5 hours<br/>or 95% weekly?}} -.->|yes: commit, write the continue prompt, stop| C([2026-11-28-overnight-continue.md])
```

Every stage from 2 to 11 goes through the gate below; Stage 1 stops at "Open the PR".

```mermaid
flowchart TD
    P[Short plan in docs/superpowers/plans] --> B[Build test first]
    B --> F1[Full suite with the shard runner]
    F1 --> V[One fresh review]
    V --> X[Fix Critical and Important, test first]
    X --> F2[Full suite again]
    F2 --> PR[Push origin and backup, open the PR]
    PR --> M[Merge to main]
    M --> BK[Back up the server]
    BK --> D[Deploy the merge commit]
    D --> H{Health check passes?}
    H -->|yes| N[Status and decision lines, notes PR merged]
    H -->|no| RB[Restore the backup, redeploy the previous commit,<br/>no more deploys tonight]
    N --> NX([Next stage])
```

### Standing authorization (from the owner, for this run only)

You may: create branches and worktrees, write code and tests, run the test suite, commit, push to `origin` and `backup`,
open PRs to `main` and merge them (merge commit), back up the server and deploy to solwise.org, but only through the gate
in "Releasing a stage". Notes PRs (status and decision lines) may be merged too.

You may not: change server secrets or `.env` values, delete data, touch Stripe, Twilio, Google Cloud, DNS, Cloudflare or
any payment, send real email or texts to anyone, or release Stage 1 (billing). Anything that needs one of these: write it
down for the morning and move on.

### Read first (only these, then only what each stage needs)

1. `CLAUDE.md`, `HANDOFF.md`, `docs/brain/00 Overview.md`, `docs/brain/03 Status.md` (top 15 lines),
   `docs/brain/01 Architecture Rules.md`, `docs/brain/02 Decisions.md` (last 25 lines).
2. This file, all of it.
3. The UI design: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` sections 4 to 8 and 13 (main choices, copy
   rules, click paths). Every stage below must respect it.

### How to work

- Use superpowers skills: brainstorming is replaced by this file (the owner approved these stages); write a short plan
  per stage with superpowers:writing-plans and save it under `docs/superpowers/plans/`, then build it yourself
  (superpowers:executing-plans). No subagent per task. Exactly one independent review per stage (a fresh subagent on the
  most capable model), then one fix pass, each fix with a failing test first.
- TDD. Tests only in pytest with fakes. **Never** run `python run.py` or import or run any app or store code outside
  pytest: it writes to the real data folder. No live Claude, Google, Gmail, Stripe or Twilio calls.
- Full suite at most twice per stage, run alone, with the shard runner from the stage's checkout:
  `python "C:\Users\ajorg\Solwise V4\.agents\tasks\solwise-ui-revamp\run_shards.py" <out dir in your scratchpad> 6`
  (main was 7038 passed, 1 skipped on 2026-11-26). Never edit source files while it runs.
- Screenshots: for every stage that changes pages, render the pages under pytest with the test fakes and shoot them
  headless (pattern: `C:\Users\ajorg\AppData\Local\Claude-Data\claude_pzs8sxrjxfjjc\side-session-notes\local_4f197114-2bff-4ff1-a811-01bf7605bfd1\test_capture_keypages.py`
  and `shoot.sh`, desktop 1280 and phone 390). Look at them before the review; fix what looks wrong.
- Long inline Python in bash heredocs fails to parse on this machine: write scripts to the scratchpad and run them.
- Page copy: plain words, no dashes of any kind in user facing text, US English, USD. At most 5 main choices per page.
  A locked or unavailable thing says why and what opens it, never a dead link.
- `ui.css` has a 30 KB budget (about 29.6 KB used). New styles must be small; reuse classes first.
- No new dependency. Keep every route, endpoint name and permission; new endpoints join their module's `ENDPOINTS`.
- Check usage with `mcp__ccd_session_mgmt__get_usage` at the start of each stage. **At 90% of the 5 hour or 95% of the
  weekly limit:** finish the task in hand, commit it on its branch (no deploy of a half stage), write the next copy and
  paste prompt in `docs/handoff/2026-11-28-overnight-continue.md` naming the exact stage and task, then stop.

### Releasing a stage (the gate)

1. Full suite green, one review done, its Critical and Important findings fixed (test first), full suite green again.
2. Push to `origin` and `backup`, PR to `main`, merge (merge commit).
3. Back up the server, then deploy the merge commit:
   - `ssh -i ~/.ssh/lightsail-oregon.pem ubuntu@16.148.95.73`
   - `cd /opt/solwise/deploy && sudo docker compose exec -T app python -m gambit.backup create --keep 14`
   - on the PC: `git archive --format=tar.gz -o <scratchpad>/solwise-code.tar.gz <merge commit>`, `scp` it to
     `/tmp/solwise-code.tar.gz`
   - on the server: `sudo tar -xzf /tmp/solwise-code.tar.gz -C /opt/solwise`, then
     `cd /opt/solwise/deploy && sudo docker compose up -d --build`. If a file was deleted in git, delete it from
     `/opt/solwise` too (tar does not).
4. Health check: `docker compose ps` healthy; inside the container `/healthz`, `/`, `/login`, `/signup` 200 and `/agency`,
   `/app`, `/work/outreach` 302; `https://solwise.org/healthz` 200 from the PC; app logs since the restart have no error,
   exception or traceback; any migration reports its new version.
5. If the health check fails: restore the backup just made (`python -m gambit.backup restore <file>` in the container),
   redeploy the previous merge commit, confirm health, write what happened in the status line, and deploy nothing
   else tonight (keep building on branches).
6. One status line at the top of `docs/brain/03 Status.md` (RELEASED, merge commit, backup file, checks, what was not
   checked) and the stage's decisions in `docs/brain/02 Decisions.md`, each under 10 lines, in a notes PR, merged.

---

## Stage 1. Agency tiers (build only, do not release)

Billing changes go live only with the owner awake.

- **Inputs:** `docs/handoff/2026-11-27-agency-tiers-build-continue.md` and the approved plan
  `docs/superpowers/plans/2026-11-27-agency-tiers.md`. Worktree `C:\Users\ajorg\Solwise V4\.worktrees\ui-design-principles`,
  branch `feat/agency-tiers-build`.
- Build all of Tasks 1 to 5, suite, one review told to hunt lockouts and free access, fix pass, suite. Push the branch and
  open the PR, but **do not merge or deploy**. Write in the morning report exactly what the owner must check and say.

## Stage 2. First run that wins (a new agency's first 15 minutes)

Today a new agency lands on an empty Today page. Leaders guide the first session to a visible win.

- A **Get started** card on Today for new agencies (until done or dismissed): 4 steps with a meter, each one click:
  1 Find your first leads (opens Leads with the agency's city and trade filled in), 2 Send your first email (opens the
  best lead), 3 Add your first client (or Won from a lead), 4 Turn on one AI agent or booking for that client.
  Steps tick themselves from real data (no manual ticks). Dismiss hides it for good.
- **Try it with sample data**: a button that fills a demo client ("Valley Plumbing", clearly marked Sample) with
  contacts, a conversation, two bookings, an invoice and a results report, so every page shows what it will look like.
  One press removes all of it. Sample data never sends anything and never counts toward limits.
- Empty states on Customers, Answer, Calendar, Money and Agents each say what goes there and offer the one action that
  fills it.
- Done when: a click path test walks a new agency from sign up to "first email drafted" in 6 clicks or fewer, and the
  sample data adds and removes cleanly (row counts back to zero).

## Stage 3. Find anything (search and command bar)

- **Ctrl K / Cmd K** (and a search button in the top bar on phones) opens one search box over: clients, contacts
  (name, email, phone), leads, conversations, invoices, and pages ("Calendar", "Add a client", "Billing"). Results grouped,
  keyboard navigable, Enter opens. Only what this member may see (reuse the existing permission reads; never another
  agency's or a hidden client's rows).
- Server side: one read endpoint returning at most 20 results, each a label, a short sub line and a URL; queries under
  2 characters return pages only. Budget test: at most a fixed number of statements however many clients.
- Plain HTML first: the existing Find page still works without JavaScript; the bar is a progressive layer.
- Done when: tests prove scoping (other agency, hidden client, client login), the statement budget, and keyboard
  behavior (rendered markup has the right roles and labels).

## Stage 4. Leads that work like a pipeline

- A **board view** of each search's leads by stage: New, Emailed, Replied, Call booked, Won, Not a fit, with counts and a
  list or board toggle (list stays the default on phones). Moving a lead is a form post (no drag needed; drag is a bonus
  if it degrades to the form).
- **Bulk actions** on the list: tick several, then Accept, Reject, or Write them again.
- **Keyboard on the lead list:** j and k move, a accepts, r rejects, e opens the email, with a "Keyboard" help line.
- **Saved searches** re-run weekly on a press ("Run again"), showing only new businesses since the last run.
- Done when: stage moves, bulk actions and re-run are covered by tests, existing lead tests stay green, main choices
  per page stay at 5 or fewer.

## Stage 5. One inbox for the whole agency

- **Answer across every business** (agency level): one list of who is waiting, newest first, each row naming its
  business, with filters by business and channel. Opening a row goes to the existing conversation page.
- **Assign to me / Assign to**: a conversation can be assigned to a member; "Mine" filter. Assignment is a new column
  with a migration (version bump, tested both ways).
- **Today digest:** the top of Today shows what happened since the member last looked (new replies, bookings, payments,
  agent drafts), each line a link.
- Done when: scoping tests (staff with a client list only see their clients), migration tests, and click path tests.

## Stage 6. Polish that reads as quality

- **Undo instead of confirm** for safe actions (archive a contact, skip a draft, reject a lead): act at once and show an
  Undo in the notice for 10 seconds. Keep confirms for anything that sends, charges or deletes.
- **Notices:** one consistent pattern (what happened, then the next step), with role="status".
- **Mobile pass:** shoot every agency page at 390 px; fix overflow, tap sizes under 48 px, and anything wider than the
  screen. Record before and after shots in the report.
- **Accessibility pass:** every form field has a label, every icon button an accessible name, focus is visible
  everywhere, headings are in order. Add a test that scans rendered key pages for these rules.
- **Dark mode:** the agency frame and every agency page read well in dark mode (tokens only, no new colors).
- Done when: the scan test passes on every page the click path tests visit, and the shots show no overflow.

## Stage 7. Monthly results that sell the renewal

- Each client's **results report** is drafted automatically on the 1st for the month before (from data that exists:
  leads, replies, bookings, payments, agent messages), waiting on the agency's Results page as "Ready to send". Nothing
  sends by itself.
- **Send to the client** posts the report link to the client's login email through the existing messaging path (only on
  the member's press; in tests the fake outbox).
- Done when: a clock driven test drafts on the 1st once, never twice, and never sends without a press.


## Stage 8. Content studio (posts, emails and blogs written for each client)

Agencies resell marketing. Solwise already knows each client's trade, area, services and reviews; use it.

- A **Content** page per client (top bar More, and a Home tile when there are drafts): a monthly calendar of drafts,
  written by Claude from the client's own facts with sources: 8 Google Business posts, 8 Facebook and Instagram captions
  (with a suggested photo idea, never a fake photo), 1 short blog post, 1 email newsletter. Seasonal for the trade and
  the month (AC in spring, heating in fall).
- Each draft: Edit, Approve, Copy, Write it again, Skip. Approved posts show a **Copy and post** button set (copy text,
  open Facebook, open Google Business) until automatic posting exists (owner setup, not tonight).
- The newsletter sends through the existing email list path, only on a press, to opted in contacts.
- Cost: one Claude call per month per client, recorded in the existing AI cost ledger; a per client monthly cap.
- Quality bar: write three sample drafts from fixture data in the plan and hold the prompt to them: specific to the
  business, no claims the facts do not support, no template phrases, under 120 words for posts.
- Done when: drafts are generated with the fake Claude client, every claim in a draft is checked against the client's
  facts (reuse the claim check pattern from research), nothing posts or sends without a press, and cost is recorded.

## Stage 9. Reviews engine

- New reviews (from the existing review request agent and any review links the client has) get a **drafted reply**,
  waiting for approval, in the business's voice.
- A **Reviews** card on the client's Home: count, average, newest three, and "Ask for reviews" (the existing agent).
- The best reviews (4 and 5 stars, consented to reuse) feed the content studio as quotes.
- The results report gains a reviews section: new reviews this month and the average.
- Done when: tests cover reply drafting, approval only, report numbers, and that a review is never quoted without its
  author's consent flag.

## Stage 10. Landing pages and source tracking

Ads and posts need somewhere to land, and clients renew when they see where jobs came from.

- **Landing pages:** per client, a page per offer from one template ("Spring AC tune up, $89"): headline, three
  points, the best review, the client's booking or form attached, brand colors. Public, light, on `ui.css`, framed like
  the other public pages (phase 5 rules), noindex until the client turns indexing on.
- **Source tracking:** every landing page, post, email and ad plan gets a short source code in its links. A lead,
  booking, form or payment that arrives with a code records its source. The results report shows per source: visits,
  leads, bookings, money (only what was recorded; never estimates).
- Done when: a click path test goes from a landing page link with a code to a booking and sees the source on the
  booking and in the report; the public page passes the phase 5 tests; no tracking of visitors beyond the code (no
  cookies, no third party scripts).

## Stage 11. Ad plans (copy, keywords and budget, ready to paste)

No ad platform access tonight (Google Ads and Meta need the owner's approvals). Make the agency fast anyway.

- An **Ads** page per client: pick an offer (or a landing page), get a drafted plan: Google search ads (headlines and
  descriptions within the platform's length limits), 10 to 20 keywords with match types, negative keywords, a Facebook ad
  (text, headline, photo idea), a suggested daily budget with the reasoning, and the landing page link with its source
  code.
- Every piece has a Copy button; the whole plan downloads as a CSV the agency can import.
- Done when: length limits are enforced in tests, nothing claims results it cannot know, and the plan links the landing
  page with a source code.

---

## Morning report

Write `docs/handoff/2026-11-28-morning-report.md`: each stage's state (released with merge commit and backup, or built
and waiting, or not started), every ruling you made, what was not checked (signed in, real phone, live services), and the
owner's to do list (Stage 1 review and release, Maps setup for the restricted Places key, Meta app review and Google
Business Profile API access for automatic posting, Google Ads developer token, anything you wrote down). Keep
it under 150 lines.
