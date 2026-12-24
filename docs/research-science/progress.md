# Progress (read this first to continue)

**DONE, 2026-12-23 about 23:00 PT. RELEASED:** PR #174, `3463fd9`, live; list built and refreshed daily; clean up done. State and rollback: the CURRENT line of `docs/brain/03 Status.md`. Everything below is history.

**READ FIRST, 2026-12-23 about 20:15 PT. OWNER SAID YES to release**, in answer to: "If both test runs pass, do you want me to commit Discover, open and merge the pull request, release it to solwise.org, and set up the daily job list on the server?" Also: "if 5 hour usage runs out, continue when it resets".
Re-test 7 (`reviews/retest-7.md`): search box **yes** as a first version; its two reversed wordings are fixed. First full suite is running. Then: `.disc-top` space under the title after a search (12 px; `discover.css` line 27), retake `screens/2-search.jpg`, second full run with `--record`, fill `@@SPEED` and `@@TESTS` in `report.md` and `@@SUITE` in `03 Status.md`, commit, PR, CI, merge, `python scripts/release.py --commit <sha> --skip-tests --yes`, on the server `sync` once by hand, live check, install `deploy/solwise-opportunities.cron`, clean up, release note.

**READ FIRST, 2026-12-23 late night (new session).** Base is now `origin/main` `4796340`, by fast-forward, no commit; all 119 changed files checked against the backup `C:/Users/ajorg/Solwise-backups/research-science-2026-12-23`. Outreach files equal main but for one line in `outreach_routes.py`.
**"Toward my goals" is OFF** (`app.config["DISCOVER_GOALS"]`, default off; what people chose is kept). A strict test (`match.is_step`) had 0 wrong on the six people it was built with and 14 wrong of 40 on twelve new ones (`reviews/retest-6.md`). Do not turn it on without a new independent test.
**Search:** retest 6 (40 new sentences: 20 right, 15 partly, 5 wrong). Its three must-fix points are done with tests (`test_opportunities_retest6.py`): what a person lacks (`query._LACKS`), LA, unknown subjects told. A recheck by the same tester is running (`check9/report2.md` in this session's scratchpad `C:/Users/ajorg/AppData/Local/Temp/claude/s/767484691465/scratchpad`).
Next: its findings; `python scripts/run_tests.py`, then `--record`; pictures into `screens/`; `@@` in `report.md`; `traceability.md` row 30; brain notes; clean up (two launch entries, previews 5071 and 5072, old scratch `sec/data`).

**READ FIRST, 2026-12-23 about 20:30 PT. OUTREACH RELEASED:** PR #173, merge `4796340`, live; backup `solwise-backup-20261224T032705Z.tar.gz`; before it `fc922c9`. Suite on it: 9,192 passed, 0 failed. Owner has a prompt for a separate session on email quality: that session owns `drafting.py` and the drafts, so do not edit them here.
Next here: bring `origin/main` into this worktree's base, sixth short search check with new sentences, full suite, `run_tests.py --record`, pictures, `@@` in `report.md`, brain notes, clean up. Discover still needs its own yes. Then the homepage approach.

**READ FIRST, 2026-12-23 late evening.** Fourth outreach test: (a) release in place of live: **YES**; (b) rely on it without reading each email: **no**. Its two HIGH points are fixed after its test (reason always shown, refusals never quoted). So the owner's condition is met: release `fix/outreach-trust` ONLY.
Now running: `scratchpad/suite8.log`, full suite on that worktree's final code. When clean: commit there, push, PR, CI, merge, `python scripts/release.py --commit <sha> --skip-tests --yes`, check live, status note. Do not edit src in that worktree while it runs.

**2026-12-23, late evening. READ FIRST.** Third outreach test: **no** (but "safer than live: yes, clearly"); filed as `reviews/business-outreach-3.md`. Fifth search test: **no, not yet**, four must-fix points; filed as `reviews/retest-5.md`; all four done, with tests.
Outreach fixes after test 3: the hold is decided before the lead is saved (so Approve shows); what a site lacks no longer proves its type; refusal rule is now "names people a business only names to refuse them, or says we do not want this" (`qualify._Refusal`); closed or moved is held with the sentence, not dropped; refusals keep the address so the owner can approve; hidden text by style sheet.
On tester 3's 50 sites: good ready 22 of 25, bad ready 1 (was 9). Refusals on MY OWN unseen sentences: 10 of 25 at first try, 0 of 30 ordinary ones held; common ones then added.
Copied to `fix/outreach-trust` (`.worktrees/outreach-trust`), still uncommitted. Running: full suite there (`scratchpad/suite7.log`) and a fourth short test (`checkbiz5`). The owner's yes was "when the new test passes": release only on a pass.

**Outreach release, state:** branch `fix/outreach-trust` (worktree `.worktrees/outreach-trust`, from live `fc922c9`) holds only the outreach fixes, 21 files, uncommitted; copied from this worktree by file, `app.py` by hunk. If outreach files change here after the third test, copy them again.
Order: third tester says releasable (or their must-fix points are done), full suite on that branch, commit, push, pull request, CI, merge, `python scripts/release.py --commit <sha> --skip-tests` (it makes the backup), check live, update `docs/brain/03 Status.md`. Going back: the old code ignores the new table, so `release.py --commit fc922c9 --skip-tests` is enough.

**OWNER, 2026-12-23 about 19:50 PT: "Yes, release first"**, in answer to "When the new test passes, should I release the outreach fixes first?" So: commit, pull request, merge and release of the OUTREACH fixes only, once the third outreach test passes and the suite is clean. Discover is NOT covered by this yes.
Branch `fix/outreach-trust` in `.worktrees/outreach-trust`, from `origin/main`.

**2026-12-23, about 19:45 PT. READ FIRST.** Running now: the full suite (`scratchpad/suite6.log`), a third outreach tester (`checkbiz3`) and a fifth search tester (`check8`). Edit nothing in `src` until all three are done.
Outreach on the second tester's 40 sites: 32 right (was 11); first tester's: 37. A lock was found and fixed: who sends for the business is asked before a transaction opens (`store._keep`, `claim_send`, `finish_send`, `suppress`).
When they report: file as `reviews/business-outreach-3.md` and `reviews/retest-5.md`, fix, rerun. **Owner has been asked whether to release the outreach fixes first; no answer yet. Nothing is committed.** The live site still lets a colleague email someone who opted out.
Then: `python scripts/run_tests.py --record`; pictures into `docs/research-science/screens/`; `@@` in `report.md`; `docs/brain/03 Status.md`, `02 Decisions.md`; remove the `discover` and `discover-agency` entries from the main checkout's `.claude/launch.json`; stop previews; delete `scratchpad/sec/data`. Then the homepage (owner: one clear promise, keep the animations and the look; show the approach first).

**2026-12-23, about 19:45 PT.** The six outreach points above are in code (`biz3.py`, `biz4.py` in the scratchpad show every edit): `needs.question_for` (ask, never claim), `qualify._Refusal`, `buyer_type._ends_there` (a business is what its name ends with) and a "no" kept on every form and held in `runs._first_details`, `store.cover` with `app.same_business`, edit rules, hidden text.
Second tester's 40 sites: good in 14 to 15 of 20 (the rest held, not lost), bad kept out 15 of 20 (was 2). Next: outreach tests green, tests for the new rules, a third outreach test and a fifth search test with new material, full suite, then the owner's yes to release outreach first.

**2026-12-23, about 19:15 PT. READ FIRST.** Full suite was clean before the last search edits: 10,598 passed, 0 failed (8 min). Engine tests 1,252 plus 106 robust pass on the current code.
**Search box, re-test 4** (`reviews/retest-4.md`): 34 right, 17 partly, 9 wrong of 60; its seven "must fix" are done with tests (two letters as degree or state, "before" a date, `search._slip`, more towns, industry jobs, "phd not required", the right town ranks first). A short fifth check with new sentences is still to do.
**Outreach, test 2** (`reviews/business-outreach-2.md`): **no**. Opt outs nearly sound. The other fixes fit the first tester's words (38 of 40 there, 11 of 40 on new sites), so stop adding word lists and change the approach:
1. **Absence is never claimed in an email.** no_booking, no_chat, no_contact_online: the draft asks ("Do people book with you online today, or by phone?") or opens with who they are; the card says "We did not find ... on the pages we read. Check before you mention it." Only measured facts are stated: no phone layout, no https, site would not open.
2. **A possible refusal is held for the owner to read, with its sentence**, not matched word for word: one sentence with a selling word (solicit, salespeople, sales pitch, marketing services, vendors, ventas) and any no (no, not, refrain, never, spam, reported, blocked). Held, never emailed, never lost: insurance plans, "no vendors fee" and patients' words must not trigger it.
3. **An unconfirmed type is held, on every form.** The main Leads form records no type (`sources.listed_candidates`) and `buyer_type.check` drops every "no": use the kind's own types there too. A "no" means "we could not confirm this is a ...", shown for approval, never counted ready, never drafted by itself. Narrow the directory rule to lists ("Top 10", plural nouns), the chain rule to locations, "Vet Center" beside animal words is a vet.
4. **A greeting uses a name only when the address carries it**; a role inbox gets "Hello" unless name and title stand on the same or next line with no words of a review, a death or a retirement.
5. **Opt outs:** `store._KEPT` must also write the agency's code for old opt outs (members known then), and joining an agency must bring a member's past opt outs with it.
6. False edits: "told me to write", "thanks for the call", "you signed up", "second notice"; do not hold "good to talk with you", "our first call is free". Hidden text is never quoted (`htmlparse`). Quote-back of their own team: do not use a `match` that says "our team". "Word Press", "our last website cost". Seller's own trade on the profile page.
Their 40 new sites, 30 drafts, edits: `scratchpad/checkbiz2/`. Then a third tester with new material. Nothing is committed.

**2026-12-23 18:20 PT.** Both reports answered, with tests; everything still uncommitted.
**Business outreach** (separate change, live code, commit and release first; files: `outreach/{store,checks,textrules,htmlparse,qualify,needs,drafting,render,buyer_type,buyers,proposal_match,proposal_sources}.py`, `buyer_vocab.json`, `crm/service.py` `same_business`, one line in `web/app.py`, `privacy.html`, `_lead_card.html`; tests `test_outreach_promises.py`, `test_outreach_truth.py`): an opt out covers the agency and outlives "Delete all my data" (table `do_not_email`, codes only, no version bump);
the claim checks opt outs again; needs only when seen, "I did not see"; the right name or "Hello"; refusals, closed businesses and planted text respected; no address as opener; buyer words read in context; a seller's own trade is not the buyer; 14 kinds of false edits held; removed facts and half addresses hold the email. Their 40 sites: 16 right, now 38. **Tell the owner: the privacy page has a new sentence; people opted out before today at an agency are covered from their own records.**
**Search box** (re-test 3): titles decide (`search.is_called`), lab/tech words, `CITIES`, small state codes, pay without k, `Ask.takes` (degree), `Ask.month`, "near me", spelling (`search.spelled`), nearest title (`place.NEAREST`), what was not used is told, never an empty page. Their 60 sentences: `scratchpad/check6/run6.py`.
Next: independent re-test of both; full suite in the background with `--record`; pictures; `@@` in `report.md`; `03 Status.md`; clean up; then the homepage.

**2026-12-23, after the reset.** Outreach report (`reviews/business-outreach-1.md`): **no**. Critical, in the LIVE product: opted-out people can be emailed again by a colleague or after "Delete all my data"; untrue needs, wrong names and ignored refusals in drafts. Fixing these first, in this worktree, in `src/gambit/outreach` and its tests only, so they can be committed and released on their own, before Discover. Then re-test 3's search points.

**2026-12-23, after 17:00 PT.** Re-test 3 (`reviews/retest-3.md`): the search box, **no**: 29 of 60 right, 18 partly, 13 wrong. Its 8 "must fix" are next, then its "can wait" where cheap. Their 60 sentences: `scratchpad/check6/run6.py 1 60`. The business outreach tester is still running: edit nothing in `src/gambit/outreach`.

**Owner's decision, 2026-12-23 about 17:00 PT:** "Yes, after this" to redoing the homepage around one clear promise. It comes after both testers' findings, the full suite and the report, as its own change. Proposed promise: type what you sell and where; Solwise finds likely buyers, shows the proof from each one's own website, and writes a first email you approve; a visitor sees a few real leads before signing up.
Use the business outreach report first: promise only what it shows to be true. Show the owner the approach before building. Do not lead with "CRM".
Owner, same day: "ensure the homepage still keeps cool animations and overall similar vibe though". So: keep the dark look, the type, the colors, Sol and the animations (`flagship.css`, `flagship.js`, `public_theme.css`); change the message, the order and what the demo shows, not the style.

**2026-12-23 17:00 PT.** Engine tests 1,331 (all pass after one test's own fix), page tests 121 before the last edits. Two independent testers are running side by side, both read only:
search box (`scratchpad/check6`, list `real16.db`) and, asked for by the owner today, the **business outreach** in demo mode with the network blocked (`scratchpad/checkbiz`). Do not edit `src` or run the full suite while they run.
When they report: copy each report to `reviews/` (`retest-3.md`, `business-outreach-1.md`), fix, test. Business outreach is live code on `main`, not part of Discover: keep those fixes small and list them apart for the owner; ask before any paid or live check.
Then: full suite with `--record`; pictures; `@@` in `report.md`; `03 Status.md`; clean up (launch entries, previews, `sec/data`). Nothing is committed; the owner's yes is needed to commit and release.

**2026-12-23 17:05 PT.** Re-test 2 (`reviews/retest-2.md`): **yes for the résumé reader, no for the search box** until biotech, self-descriptions and pay were fixed. All answered with tests:
`Ask.pay` (US dollars a year, hourly turned into yearly), `Ask.sector` "biotech" (the companies, `organizations.BIOTECH`), what a person says of themselves is not searched for (`query._HAS`, `_IS`), words a quarter of all postings use are dropped (`search.plain_words`).
Résumés: a degree begun with no end is being studied, town and state with no comma, date over the school, BS/MS together, more names of degrees. Their 90 résumés are tests now. List: `real16.db`.
Next: a third independent test, of the search box; fixes; full suite with `--record`; pictures; `@@` in `report.md`; `03 Status.md`; clean up. Nothing is committed.

**2026-12-23 16:35 PT.** Re-test 1 (`reviews/retest-1.md`): "no, not yet". All nine findings answered with tests (`test_opportunities_resumes.py`, `test_opportunities_retest.py`):
the résumé reader is rewritten around whole education entries (school, degree and date together, `degrees.read`); countries are places (`query.COUNTRIES`); clinician awards are found by profession (`search.for_doctor`);
MD beside simulations, a PharmD student, a dentist's years, "degree or 1+ years", "equivalent combination" and "2 to 6 years" are read right. New: the page shows once what it read of the person's level and asks "Is that right?" (`own.Prefs.level_read`), and again when the résumé reads differently.
List now `real15.db`. A second independent tester with new résumés is running (`scratchpad/check5`). Then: fixes, full suite with `--record`, pictures, `@@` in `report.md`, `03 Status.md`, clean up. Nothing is committed.

**2026-12-23 16:10 PT.** Full suite clean on the code before today's afternoon fixes: 10,099 passed, 0 failed. F1 to F11 and the leftovers R10, R11, U10, U14 are fixed with tests (`test_opportunities_whose.py`); U13 stays as it is (a thin card with links). Also fixed: a link with only `?q=` is read as a search; 200% text on a phone no longer overlaps. "Toward my goals": known wrong in the first ten fell from 29 to 20 over six people, 21 not graded. `ec99f2a02224fe` is cut in the employer's own page.
Running: an independent re-test (résumés, matching, searches) on `real14.db`, and a live run into `live.db`.
Next: fix what the re-test finds, full suite with `--record`, pictures, fill `@@` in `report.md`, `03 Status.md`, clean up. Nothing is committed.

Updated 2026-12-23 09:30 PT. Worktree `.worktrees/research-science`, branch `feat/research-science`, from `fc922c9`. **Nothing committed.**
Owner's words: "go through all necessary phases", "allow me to wake up to the finished product", "if you run out, and usage resets,
continue automatically", "maintain an uncompromising UI/UX quality standard", "ten highly relevant ... more valuable than one thousand".
Not authorized: commit, push, deploy, spending, new keys, email or text alerts.

## Built and tested
| Part | Where |
|---|---|
| Registry, tagger, catalogue, sources, sync command | `src/gambit/opportunities/` taxonomy, tagging, catalog, sources, sync |
| Search, sentence reading, URL state, matching, résumé profile | search, query, place, match, profile |
| Kept searches, stages, notes, what is new, closing soon | own (store `discover.db`), follow |
| Checklist and note from the person's own résumé lines | prepare |
| Page, both sides, skills page, first résumé on the page | `web/discover_routes.py`, `discover_view.py`, `discover_business.py`, templates `work_discover*.html`, `_discover_parts.html`, `static/discover.css`, `discover.js` |
| Menu, phone bar, breadcrumbs, Home line, Today row, Search entry, Delete all data | `ui_nav.py`, `base.html`, `app.py`, `agency_routes.py`, `crm/search.py`, `crm/today.py`, `_leads_waiting.html` |
| Tests | `tests/test_opportunities_*.py`, `test_discover_*.py`, `opportunity_fixtures.py` |

Numbers so far: 2,216 real records (613 to 614 jobs from Greenhouse, Lever, Ashby; 777 from SmartRecruiters; 851 grants), 57 employers.
Benchmark on the first 1,443: P@5 0.90, P@10 0.86, nDCG 0.89 (judged by the builder); quotes 0 wrong of 5,504; median 10 ms.
40 random records compared live with their sources: all agree. First full suite 9,234 passed, 0 failed.

## Reviews
- UX audit 1 (`reviews/ux-audit-1.md`): 35 findings, 5/10. All answered in code; seen at 1280 and 390 px. Not re-audited yet.
- Security (`reviews/security-code-1.md`) and science (`reviews/science-audit-1.md`): still being written at 03:30. **Read and fix.**

## Now (2026-12-23, after the 12:50 PT reset)
Owner, 12:24 PT: **"keep going until all the findings are fixed"**. **Science audit 2: N1 to N12, N14 to N18 are in code with tests** (`test_opportunities_rules.py`, `_person.py`, `_awards`, `_catalog`,
`_narrow`): planned dates, shut out, nationality and permission rules, one subject for each degree (and a field for it on the page about you), years for each degree, lowest degree, studies, awards from NIH's own
pages, "limited competition" told apart, notice end dates and required first steps, science roles, employer's words, requests for information. **Search:** narrow words stay narrow (`taxonomy._WHOLE`, `_ALIKE`,
`says`), nothing is loosened any more; when fewer than ten match, near ones are listed apart with what each misses (`search._near`, `Found.close`, "Close, but not all of it").
**N13:** benchmark has three question sets and the six people; results nobody judged are counted. Left: matching (first ten for six people), N19, an independent re-check that also grades what is not graded.
Tools: `dump5.py real7.db`, `side.py real7.db s3 r6`, `roles.py`, `readq.py "a sentence"`, `scripts/benchmark_discover.py`.

**15:10 PT: final check (`reviews/final-check.md`): NOT YET.** The list is good enough for a first version; reading the person is not. F1 critical, F2 to F5 high, F6 to F9 medium, F10, F11 low. **Do next:** F1 to F4 in `degrees.py` (a degree counts only when its line or cell starts with a degree, a school or a date; else ask; every degree held is tested; more degree names), then F5 to F11, new resumes read by someone independent, live list, full suite, report, clean up.

**14:30 PT: two independent re-checks landed.** `reviews/science-audit-3.md` (10 fixed, 3 mostly, 5 partly; new R1 to R14: 1 critical, 7 high) and `reviews/ux-audit-3.md` (7 of 10, not ready; U1 to U19, 5 high). **Do next, in order:**
1. **Done 15:00 PT:** R1 to R14 in code, 929 engine tests pass (`tests/test_opportunities_recheck.py`), the ids checked with `r14.py`. The third reviewer's blind grades are in `benchmark.json`.
2. **Done in code 15:50 PT, look at it in the browser** (`tests/test_opportunities_design.py`, end of `test_discover_web.py`; seen at 1366 and 390 px, page 0.88 / 0.82 / 0.72 after them, current list `real12.db`). U1 to U19 were: U1 visa as a filter and on rows; U2 real titles found; U3 typed title before the resume, "no degree"; U4 "within one year of", three-year term, "mid-senior", our words in quote marks; U5 Undo for unsave (keep note and stage) and for a removed search.
3. **Done:** merged; page 0.93 / 0.80 / 0.69 against plain 0.60 / 0.68 / 0.35. Was: `<scratchpad>/recheck/grades_questions.json` and `grades_people.json` into `benchmark.json` (blind grades: 242 and 75), measure again.
4. A short independent check of these fixes, then the live list again (`live.db`, all 65 sources answered on the last run, 40 records compared: all agree), the full suite, `--record`, `report.md`, clean up (launch entries, previews, `sec/data`).

## Before that (2026-12-23, 09:30 PT; the 5-hour limit was at 89%, it resets at 12:50 PT)
**Second experience review landed** (`reviews/ux-audit-2.md`: 6.5 of 10, was 5; 25 of 35 old findings fixed, 10 partly; 21 new, N1 to N21). **Answered in code with tests
today** (`test_opportunities_said.py`, end of `test_discover_web.py`): N1 sort, N2 one résumé form, N3 results in view (first result at 344 px, three whole rows at 1366x768;
two on a phone), N4 scroll, N5 ruled out words and states ("not in California" now leaves it out) and the PhD filter, N6 true rows, N7 SBIR first and "nothing says it is for
postdocs", N8 stage and note beside Saved, saved as you leave them, N9 similar, N10, N11 failures, N12 one fixed message, N13 no green, N14 get ready, N15 find a skill and
"I know X", N16 business side, side and searches remembered, N17 most, N18 quotes, N19 old notices, N20 box cleared, most of N21, and the word list.
**885 tests around Discover passed before the last three small edits** (phone layout, "Wants X or similar", `in_sentence`); the three files they touch pass.

**Second science review landed 09:30 PT** (`reviews/science-audit-2.md`, 147 lines, read it first): **not ready to rely on.** Copied facts right, 11,434 quotes word for word; 4
critical, 9 high, 5 medium, 1 low. **These come before everything below, tests first:** N1 forecasts show the application deadline as the day to expect the call (247 of 257);
N2 "not eligible" read as what is asked for (graduate students, degree holders); N3 nationality and work permission rules hidden on 233 jobs (Eurofins, CERN); N4 untrue
words about the person ("a Bachelor's degree in Example University", a second subject given to the wrong degree); N5 a PhD holder told too many years; N6 wrong lowest degree
(associate); N7 subjects compared wrongly (biology against molecular biology); N8 clinician K awards; N9 single dated NIH calls; N10 a narrow phrase widened in silence
("heart disease"); N11 "Not open to all" wrong on 17; N12 science roles left out (CERN summer and doctoral, "MSL", a PhD internship); N13 grade the plain text search fully before
quoting it (fully graded 0.61 against our 0.83 on my questions; 0.67 against 0.65 on audit 1's; 0.39 against 0.35 on its 15 new ones: **our search is not yet better than a plain
text search on questions I did not write; the report must say so**). Matching: 16 of 60 sound for "Fits me now", 7 of 60 for goals; F31 ranks 71st for a neuroscience PhD student.
Lower six of my own grades by one step, as it says.

**Do next, in this order**
1. `python <scratchpad>/quick.py -a` and `node --test tests/js/discover.test.cjs`. Restart the previews (they serve `real4.db`).
2. Look again: phone after a search must not scroll sideways (it was 502 px wide; `.disc-top` got `minmax(0,1fr)`, not checked yet); Business with nothing says "0 results" above
   "No leads yet" (hide the count); agency phone bar should mark Discover as current (old finding 33); focus after "Try again".
3. **Second science review:** was still running at 09:30 (`reviews/science-audit-2.md`, grades in `<scratchpad>/sciaudit2/grades.json` and `new_questions.json`). Fix critical, high,
   medium with tests first; merge the grades into `benchmark.json` ("auditor"), add its new questions as a third set.
4. One real live run: `python -m gambit.opportunities.sync <scratchpad>/live.db` (about 1,700 polite requests), then the benchmark, and 40 records against their sources.
5. Browser check at 390, 820, 1180, 1280, 1440 px, both frames; final pictures into `docs/research-science/screens/`.
6. Full suite (`python scripts/run_tests.py`; last full run 9,737 passed, before today's page changes), then `--record`.
7. `report.md`: fill the places marked `@@`, the gates and the scorecard; check `traceability.md`; `docs/brain/03 Status.md` and `00 Overview.md` (01 and 02 are done).
8. Remove the two launch entries `discover` and `discover-agency` from `C:/Users/ajorg/Solwise V4/.claude/launch.json` (backup in scratchpad `launch.backup.json`); stop the
   previews; delete `<scratchpad>/sec/data` (2.2 GB, made by our own reviewer).

Scratchpad: `C:/Users/ajorg/AppData/Local/Temp/claude/s/989869091388/scratchpad` (`preview.py`, sign in at
`http://localhost:5071/__in?who=alex@test.co&resume=1&on=1&next=/work/discover`; agency on 5072).
**Rules:** tests first; no new dependency; pages never call out; never name odds of being hired; an inferred need is never called a
request; "organizations only" is said to everyone; match the #172 Leads pages; no claim of beating anyone without evidence.

## Decisions made without the owner
1. Grants.gov, Greenhouse, Lever, Ashby and SmartRecruiters are used; NSF's undergraduate directory is only linked (its robots.txt says no).
2. No match percentage: a count of named skills and reasons instead. 3. Résumé matching is off until the person turns it on.
4. Office, sales, security, shipping and IT roles are left out; software and engineering only when the posting is about a science field.
5. "Unrestricted" grants never say "a person can apply". 6. Business on Discover reads leads; every action stays on the lead's page.
7. Alerts are in the app only. 8. Discover is offered only on a server that has the catalogue file.
