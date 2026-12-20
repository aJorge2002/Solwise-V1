# Contact Intelligence: progress and handoff (started 2026-12-19, Claude Code)

Worktree `.codex/worktrees/contact-intelligence/Solwise V4` (under the user folder), branch `codex/contact-intelligence`,
base `2781bfe` (PR #155, released). Everything is UNCOMMITTED; the owner approves commits.

## Places outside version control
- Frozen benchmark: `..\public-eval\` (sample.json sha256 `7231575a…457de2`, verified 2026-12-19). Never edit.
- Results, one folder per stage: `..\eval-results\v<N>-<name>\` (raw rows stay here, never in the repo).
- Backup of Codex's uncommitted work as found: `..\backups\2026-12-19-start\` (`tracked.patch`, `untracked.tar`).

## Log
- [x] Verified branch, HEAD, worktree list, sample hash. Backed up the uncommitted diff.
- [x] Reproduced Stage A/B (`scripts/replay_public_contacts.py`) and Stage C (`again.py` copy in `eval-results\v0-baseline`):
      identical to the reported numbers (67 email, 26 roles, 1 paired, 123 phone, 65 form, 126 any, 94 addresses).
- [x] Website discovery in the app: `discovery/website_index.py` (Overture regional SQLite, builder + read-only lookups),
      `outreach/website_match.py` (confirmed/likely/ambiguous/rejected/none, verify on the site, redirects),
      `outreach/website_discovery.py` (lookup/check/manual/apply/restore), runs store `details.website_research`
      for no-site and broken-site leads (local only), routes `website/find|use|correct|restore`, `RunDeps.sites_db`
      from `GAMBIT_SITES_DB`. Tests: `tests/test_website_discovery.py`, `tests/test_website_discovery_web.py`.
      Replaces Codex's `place_match.py` (its rules are inside website_match; delete place_match once reviewed).
- [x] Benchmark runner `scripts/benchmark_contact_intelligence.py <public-eval> <eval-results/vN-name> [--refresh]`.
      Results so far: v1 (index only) 14 confirmed sites; v3 (+ listed-site redirects) 16; v4 (name fixes) 20 confirmed,
      20 likely; email 70/300, roles 27, phone 126, form 65, any 129. A bakery's hijacked site is now rejected (was a
      false positive in Codex's Stage C). Refresh snapshots are shared in `eval-results/refresh-snapshots/`.
- [x] Email (v5-email): Cloudflare `data-cfemail` decoding (visible elements and `/cdn-cgi/l/email-protection#`
      links), same-domain general inboxes from the page's own script data ("In the page's data", at most 4 addresses
      on the page, no personal-looking ones), brand-named free mailboxes shown on the site (other domain, review).
      Benchmark email 70 -> 75 (all 5 new addresses checked: the business's own inbox on its own domain). Two
      websites went likely -> ambiguous from the stricter short-name rule (needs two location details). The
      benchmark now uses `contacts.email_kind`. Tests: `tests/test_contact_page_formats.py`.
- [x] Decision-maker: role ranking widened (office/practice manager for office services such as pest control and IT
      support; grounds for landscaping; business manager for accounting). Name extraction was not loosened: the
      remaining misses on the sample are first-name-only staff and titles that list other businesses. Roles stay 27.
      Not done: profile services in search-time research (the manual "Research further" already uses them),
      size-aware owner vs department ranking.
- [x] Leads UI: website and contact panels on cards and held rows; screenshots at desktop, tablet and mobile with
      fictional data in `eval-results/screenshots/` (scratch preview, not in the repo).
- [x] Independent reviews (two agents, four areas). Fixed: Find after Use dropped the listing website; no feedback
      after Find; store result ignored; long typed URL cut; directory pages reached "confirmed" (now the host must
      carry the name or the listed site must forward to it); substring name matches ("nova" in "Innovation"); street
      and phone matched across text; "Use" offered on unread suggestions (now only confirmed, or likely whose pages
      were read and show the name); page-data keys too broad (admin/user/login keys dropped); brand mailbox too loose.
      v6-review-fixes: 20 confirmed, 18 likely, email 74/300, phone 126, any 129. Open nits: stale research still
      counted in the coverage line; Codex's `outreach_start` doubles the homepage byte limit (confirm intended).
- [x] Final full suite after the third pass: 8626 passed, 19 skipped, 0 failed (eval-results/full-suite-5.log); node 16/16; git diff --check clean; deploy files LF.
- [x] Outstanding items (second pass, all checked against the code):
      1. Coverage line: now `website_discovery.coverage`, counted after unavailable addresses are removed and never
         from stale research (tests in test_website_discovery_web.py). Wording: "N more suggested by research".
      2. Profile services in search research: `RunDeps.service_for`, set for profile searches in launch_run, same
         helper as "Research further" (tests in test_contact_review_limits.py and journey A).
      3. `outreach_start` (Codex): kept. A homepage up to 2 MB costs one follow-up page, so a site's maximum stays
         3 MB; robots.txt still checked; covered by test_contact_review_limits.py.
      4. `place_match.py` deleted (copy in backups/2026-12-19-start/untracked.tar); its spelling rule moved to
         website_match.
      5. Index operations: `deploy/build-sites.sh`, `deploy/solwise-sites.cron`, `GAMBIT_SITES_DB` in env.example,
         `docs/website-index.md`, tests in test_website_index_ops.py. The tests found a real bug: the default area
         starts with "-", so `--bbox "$bbox"` failed; now `--bbox=`. Measured locally up to 1.5 million places.
      6. Benchmark v7 (new directory, earlier runs kept): identical to v6.
- [x] Third pass (2026-12-19 evening):
      - Résumé navigation: the existing `/work/outreach/resume` is in the desktop sidebar (workspace and agency), the
        phone tabs (workspace) and the agency More page ("You" group, in place of "Outreach", which repeated the
        Leads tab; More keeps at most 5 groups). Marked current on its pages. Phone tab labels stay one line (rules in
        product.css, as ui.css is at its size budget; "Your results" shows an ellipsis under about 420 px). Test:
        `tests/test_resume_navigation.py`; seven existing nav tests updated to the new item. Walkthrough in the browser
        preview: desktop sidebar, phone tab, agency sidebar, agency More page, each opening the page.
      - Copy email buttons: each has a label naming its contact ("Copy email for <name>, <title> at <business>",
        "Copy <business> inbox <address>"); the handler announces "Copied: ..." and restores it. Test in
        test_contact_discovery_web.py.
      - Index download and build end to end on a small public area (details in `docs/website-index.md`): found and
        fixed a build bug (0 places from the real CLI output) and an "A+"/"A Plus" name bug. Benchmark v8
        (`eval-results/v8-e2e-fixes`): identical to v7 on all 300 rows.
- [x] PR review (2026-12-19 night; PR head dff7deb, base main 2781bfe; independent reviewer plus own checks).
      Fixed, uncommitted, each with a regression test:
      - htmlparse `DATA_EMAIL_RE` backtracked quadratically on hostile inline scripts (4 s per 80 KB, about 100 s for
        400 KB, process-wide stall): key parts bounded.
      - website_match: a listed domain forwarding to a roundup page came out confirmed; the forward now proves
        ownership only with the name in the landed page's title.
      - Contact research saved after the website changed meanwhile: saved only while the lead still uses the website read.
      - Correct website refused the owner's own square.site/wix/godaddysites/business.site address (typed only).
      - build-sites.sh pins overturemaps==2.2.0; website_index fsyncs the new file and folder around the rename.
      Benchmark v9 (`eval-results/v9-pr-review`, sample sha256 verified): one row changed, a forwarded site whose title
      lacks the name went confirmed -> likely, so email 74 -> 73 (precision first, accepted).
      Linux container validation: bundle at docs/validation/pr156-2026-12-19 in the main checkout (untracked); smoke
      dry-run passed on Windows. NOT executed on Linux: no local Docker/WSL; cloud VM not started (95% usage rule).
      Final checks on the fixed code: full suite 8630 passed, 0 failed, 19 skipped (eval-results/full-suite-6.log);
      node 16/16; git diff --check clean.

## Remaining limitations
- The 70% email goal is not met (74/300). The rest have no website, publish no email or refuse robots.txt.
- The sample was used during development: not a blind evaluation. A fresh sample would measure precision honestly.
- `build-sites.sh` has not run as one script on Linux: no WSL or Docker here, and installing them is system software.
  Its steps were run one by one on Windows (download, build, refusal, refresh, app lookup). Unverified: the systemd-run
  fence, chown, the build inside the container, cron, and a full western-US download (row count unknown; at 1.5
  million places expect about 880 MB plus 2.7 GB of disk during a build).
- A business whose site uses a different name than its listing ("Movers" for "Moving") is rejected even when the
  phone matches; a softer "likely" in that case is a possible follow-up (precision was kept first).
- Profile ranking is not in the benchmark (it uses one fixed service); it is covered by tests only.
- Size-aware owner vs department ranking is not done. Staff listed by first name only are not extracted.
- Codex's other benchmark scripts (benchmark_contacts.py, benchmark_contact_roles.py, replay_public_contacts.py) are kept.
- Fixed later the same night (uncommitted, tests added): takeover detection (a CJK title with the Latin name, and
  "casino"/"betting"/"escort" inside the name or once in the text, no longer reject); one index build at a time
  (flock in build-sites.sh before the cleanup trap, plus an OS lock in website_index.build); the download is bounded
  (SOLWISE_SITES_DOWNLOAD_TIMEOUT, default 3600 s). Benchmark v10 = v9 on all 300 rows (73/300, stricter rule kept).
  Full suite 8632 passed, 0 failed (eval-results/full-suite-7.log); node 16/16; diff check clean. Patch refreshed
  (sha256 691d08a9...). Linux run still pending: push-for-approval.sh (orphan branch, public repo, free runner).
- Review findings left open (low): a restored 'corrected' finding still shows "Website entered by you"; the 30% change
  gate has no override; index records keep unused Overture emails.
- PR #156 has these review fixes uncommitted on top of dff7deb.

## How to resume
Read this file, then `docs/benchmarks/contact-intelligence.md` once it exists. Re-run the baseline with the commands above.
