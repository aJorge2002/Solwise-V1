# Leads product experience: completion report (2026-12-23)

Branch `ui/product-experience`, brought up to `a069a5f` (main) on 2026-12-23, worktree `.worktrees/product-experience`. **The
redesign is not committed, pushed or deployed.** Audit, model and plan: `plan.md`. All evidence uses fictional data on a local copy.

## 1. Summary
Lead Finder, Opportunities, Outreach and Business Profiles are one area of the app (`/work/outreach*`) built in four projects.
It now behaves like one: one tab bar, a list of every lead, a page per lead, and one rule that says what each lead needs next,
read by Home, Find buyers, Your leads and the lead page. An independent audit rejected the first version; its findings were
fixed and checked again (section 9). **It also found that an email you accepted still went out after you moved that lead to
Not a fit or Won. That fix was released on its own on 2026-12-23 (PR aJorge2002/Solwise-V1#171).**

## 2. Root causes
1. Leads were shown the way they are stored, inside the search that found them: no list, no page, no way back.
2. Each project brought its own navigation and words: two tab systems, two search pages for one engine.
3. Each page read only its own table: Home knew nothing about leads; the call list knew a name and a number.

## 3. Information architecture
**Find buyers, Your leads, Call list, Proposals, Business profile**: same tabs, same highlight, same breadcrumb parent on every
page. A lead is a record with its own address; a search is where it came from. Every old address still works.

## 4. Journeys, measured
Real clicks in Chrome at 1440 x 900, same data, the old version on its own shortest route.

| From Home | Before | After |
|---|---|---|
| Reach the follow up that is due | 2 clicks | 1 click |
| Read, accept and send one email | 6 clicks, 810 px scrolled | 4 clicks, 264 px |
| Reach a call with its reason beside it | 3 clicks, 2,142 px | 2 clicks, 0 px |
| Everything known about one business (from results) | 2 clicks, 383 px | 1 click, a page load |

| Results page | Before | After |
|---|---|---|
| Card height | 392 to 562 px | 155 to 208 px |
| Whole leads per screen at 1440 x 900 (measured by the auditor) | 1 | 3 to 4 (2 to 3 at 1366 x 768, 1 to 2 on a phone) |
| Find buyers button on the first screen, new user | never | at 1440 x 900 and 1366 x 768; not at 1280 x 720 or on a phone |

These count interactions. **No user has tested this**, so nothing here shows better comprehension, conversion or satisfaction.

## 5. What changed
- **Your leads** (new, `/work/outreach/leads`): every lead by what it needs, in the order to do it, or by stage.
- **A lead's page** (new, `/work/outreach/leads/<id>`): next steps with their actions, fit, contact, evidence, history.
- **Results**: compact cards, counts said once, Send stays in view, Undo in the card.
- **Find buyers**: shorter form, what is waiting, one press search from a saved service, email setup in one place.
- **Call list**: why you are calling, what to say, last note, one line to log it.
- **Business profile, Proposals**: the area's tabs; one word for a published request ("proposal request").
- **Home**: leads that need you, for agency members and for people with no agency.
- **Safety**: closed leads are never emailed; Send on a lead's page sends that lead only; They replied sets the stage.

## 6. Design rules used
Page for a record. Fold for detail of the thing above it. Tabs only for places in the area. Pill for status, never a button.
One main button per card. No dialogs. A press returns you where you pressed it. Existing colours, type and spacing only; no
new dependency, network call or database change. The second tab system was deleted.

## 7. Before and after
In `screens/`: `results`, `results-phone`, `find-buyers`, `call-list`, `business-profile`, `home`, `no-agency` (before beside
after), and `your-leads`, `one-lead` (new pages).

## 8. Scores
Internal only. **They are the independent auditor's, not the author's.** Weighted by the brief: old **4.9**, new **7.3** of 10.
The target of 9.0 is **not met**.

| Area (weight) | Old | New | What limits it |
|---|---|---|---|
| Information architecture (12) | 4 | 8 | Leads and proposals stay separate kinds of record |
| Navigation and orientation (10) | 5 | 8 | |
| Workflow continuity (15) | 3 | 7 | Replies arrive in Gmail; Solwise cannot see them |
| First-time comprehension (10) | 5 | 6.5 | Home is still headed for reports; no user research |
| Visual hierarchy (10) | 5 | 7.5 | |
| Component consistency (10) | 5 | 7.5 | Profile pages keep their own `bp-` styles |
| Cognitive efficiency (8) | 4 | 7.5 | |
| Accessibility (8) | 7 | 7.5 | No screen reader test |
| Responsive (5) | 7 | 8 | |
| Technical integrity (8) | 6 | 6 | Scored before the last fixes; the auditor expected about 8 after them |
| Interaction speed (4) | 7 | 6.5 | Section 11 |

## 9. Independent audit
A separate reviewer who wrote none of this tested both versions, twice.
- **First pass: "not ready to ship".** 15 findings, 1 critical, 6 high. Worst: a lead marked Not a fit was still emailed. It also
  showed the first journey measurements were unfair to the old version; section 4 uses corrected ones.
- **Second pass: 13 of 15 held.** It found the same gap in follow ups, and a bug the first fix introduced.
- All findings but two were then fixed, each with a test that failed first. The last fixes have tests but **no third audit**.
- Not fixed: a first email accepted earlier can still go to a lead you marked Replied by hand (R7, judgement); board columns
  past the third need sideways scrolling (now said on the page).

## 10. Tests and accessibility
- Full suite after bringing in main `a069a5f`: **9,019 passed, 0 failed, 20 skipped**. JavaScript: 16 passed.
- Script checks on 24 pages, 5 widths from 320 to 1440 px (128 combinations), run again after that: no overflow, contrast, naming, duplicate id or
  heading failures. Focus was never hidden behind a bar at 4 window sizes. The baseline was already good on the first group.
- Tests changed because the page moved on purpose carry a dated comment. New: `test_worklist.py`,
  `test_leads_workspace_pages.py`, `test_leads_audit_fixes.py`; `test_a11y_scan.py` now covers the whole area.

## 11. Risks and limits
- **Speed:** with 2,000 leads, Home and Find buyers take about 35 to 55 ms longer. Results are unchanged.
- **Not tested:** real Gmail, a search while it runs, profile searches with results, a real phone, a screen reader, two people
  pressing Send at the same moment.
- **Found, not fixed:** deleting a search frees its lead ids but keeps call list entries, so a new lead can be told it is
  "already on" the list. The new pages guard against it; `call_add` does not.
- **Merge:** up to date with main `a069a5f`. Older uncommitted work from 10 to 17 December in `Solwise V4-leadquality`,
  `remote-jobs-phase1`, `remote-jobs-verify-main` and `codex/proposal-manual` touches some of the same files.

## 12. Decisions made without you
1. A lead has its own page; the search is only where it came from.
2. Business profile and Résumé highlight Leads in the sidebar (they had their own highlight since 2026-12-19). Both stay in More.
3. Follow ups due moved from Find buyers to Your leads.
4. "Opportunity" and "posted project" became "find buyers" and "proposal request".
5. Closed leads are never emailed, and accepting a Not a fit lead's email reopens it. Already live (#171).
6. They replied moves the lead to Replied.
7. "Accept" was kept.

## 13. Later, not done
Test with 5 real first-time sellers. A side panel for working a list. Name search in Your leads. Fold `bp-` styles into the
shared ones. Fix the reused id in `call_add`. Remove the unused `work_outreach_run.html`.

## 14. Changed files
`git status` in the worktree is the full list. New: `outreach/worklist.py`; templates `work_outreach_leads`, `work_outreach_lead`,
`_lead_card`, `_call_log`, `_leads_waiting`. Highest risk to review: `outreach/sending.py`, `outreach/store.py`,
`web/outreach_routes.py`. Rollback: nothing is stored differently, so reverting the branch is enough.
