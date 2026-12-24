# Research & Science on Solwise: completion report (2026-12-23)

For the owner. Built on branch `feat/research-science` (worktree `.worktrees/research-science`), now level with main `4796340`. **Nothing is committed,
pushed, deployed, paid for or sent.** Counts are from the list of 2026-12-23, read from 65 sources with none failing. Requirement by requirement: `traceability.md`.
Words used for state: *implemented, tested, independently verified, partial, proposed, deferred, blocked, unverified*.

## 1. Summary
Solwise now has a second side to **Discover**. A person says what they are looking for ("neuroscience fellowships for graduate students") and gets real
openings from 62 science employers and the federal research notices on Grants.gov: 2,173 records (1,325 jobs, 848 notices). Each one says who may apply, what it asks for
and why it may suit them, with the posting's own sentence beside every requirement. With a résumé they already gave Solwise (or a few ticks) the list is
put in order by fit. They can save, set a stage, write a note, keep a search and see what is new. The **Business** side uses
the same page for leads, requests and small-business funding.

**Is it finished?** The product is implemented and tested, and independent testers looked at it eleven times. The last one says yes to the search box as a first version and no to "Toward my goals", which is switched off. It is **not live**, no real person has
used it, and three things decide its worth to scientists: university jobs (there are none), interviews (none held), and a yes from you to release.

## 2. Where the code stood (deliverables 2, 3, 4)
`plan.md` §1. Reused: the résumé reader, Leads and its page, requests found, accounts, CSRF, owner isolation, Delete all data, the design tokens and page
frames, the "file built offline, pages only read it" pattern. Missing before: any opportunity record, filters, matching, saved searches. No full test run was
made before the first change; main's own record is 8,945 passed on `3c133d1`.

## 3. Competitors, difference, market, price (5 to 9, 40)
`market.md`. In short: job boards are free to people and paid by employers; funding search is sold to institutions; the money goes to companies that own
expert supply (Mercor, Handshake). Nobody found shows jobs and funding together with the source line behind each requirement. **Solwise has not been shown
to be better than any of them.** First market to test: undergraduates with code or maths moving into biology and AI research. Pricing is a list of ideas.

## 4. Fields and kinds (10)
One registry, `opportunities/taxonomy.py`: 37 fields, about 60 skills in five kinds (language, software, lab, computational, data), 9 kinds of opportunity, 7
levels, 6 kinds of applicant. A field is never used for a technique. Words with two meanings have rules ("GCP" beside a clinical trial is Good Clinical
Practice). A narrow word stays narrow: "leukemia" is not swapped for "cancer" in silence. Names follow common OECD and OpenAlex usage; codes are not mapped.

## 5. Sources (11, 12, 14)
| Source | Decision | Terms and limits | State |
|---|---|---|---|
| Grants.gov | Approved | Free, no key; its notice is on the page | Live |
| Greenhouse, Lever, Ashby, SmartRecruiters | Approved with restrictions | Official public job interfaces; short quotes and a link to the posting | Live, 64 boards |
| ROR (registry of research organizations) | Approved | CC0; read once, 52 entries matched by hand on their website | In the code |
| University job feeds | **Needs their permission** | The feeds work (UNC 483 posts, Kentucky 875, Georgia 781, NC State 424) but robots.txt asks tools to stay out | Not used |
| USAJOBS, SAM.gov | Needs a key | Free, on request, in the company's name | Blocked on you |
| NSF student research directory | Rejected | robots.txt says no | Linked only |
| SBIR.gov | Deferred | Refused us on 2026-12-23 | Its notices reach Grants.gov |
| EU funding portal, UKRI | Deferred | Open feeds exist; few people here can apply | Not used |
| ResearchHub, EURAXESS, Nature Careers, LinkedIn, Handshake | Not used | No official feed for this use was confirmed | |

**For counsel:** how much of an employer's posting may be stored to make search work. We store the text, show short quotes and link to the original.

## 6. Data (13, 15, 16, 17, 32)
Two new files, no change to any existing database: `opportunities.db` (public facts, rebuilt by a command) and `discover.db` (each owner's saved ones,
searches, choices). There is nothing to migrate.
| What | Now |
|---|---|
| Records | 2,173: 1,210 jobs, 99 internships, 15 postdocs, 755 grants, 41 career awards, 36 training grants, 15 fellowships, 2 contracts |
| From | Grants.gov 848, SmartRecruiters 681, Greenhouse 529, Ashby 94, Lever 21 |
| Employers | 62. **Two of them, Eurofins (307) and AbbVie (290), are 45% of the jobs** |
| Jobs that state pay / a degree / years | 75% / 88% / 61% |
| Notices with a closing date / a top award | 68% / 31% |
| Records with a field we recognise | 73% |

Quality of the list: 13,433 quoted facts checked by script, 0 not word for word in their posting; 1,101 more come from a form the employer filled in, and the page says so. 40 random records were compared with their live sources: all agreed. The reading itself (which degree, who may apply) was wrong in places in every review; what was found is fixed, and more will be found.
Ingestion: `python -m gambit.opportunities.sync`, the last run read 2,201 records from 65 sources, none failed. A partial or odd answer is a failure and closes nothing; one source failing stops no other.

## 7. Search, filters, matching (18 to 22)
| Questions | Page, right in the first five | Plain text search |
|---|---|---|
| 20 of 24 the builder wrote | 0.88 | 0.59 |
| 20 by the first reviewer | 0.78 | 0.68 |
| 15 by the second reviewer | 0.67 | 0.35 |

These sets were seen while fixing, so they guard against getting worse and prove little. **Fresh sentences say more:**

| Independent test | Right | Partly | Wrong |
|---|---|---|---|
| 3 (60 sentences) | 29 | 18 | 13 |
| 4 (60) | 34 | 17 | 9 |
| 5 (50) | 27 | 16 | 7 |
| 6 (40) | 20 | 15 | 5 |
| 7 (30), after the last fixes | 16 | 11 | 3 |

So about **half** of new ordinary sentences are fully right, a third partly, and one in ten wrong. That share has hardly moved in five rounds. What did change: the wrong ones used to look like answers; most now say what was not used. No working scientist has graded any of it.


- **Filters:** counts were compared with recounts in 1,500 random searches by the security reviewer: none wrong without "Show them"; the rule for that case is now written and tested.
- **Résumé reading:** the first reviewer's six résumés had three misread degrees; all fixed, 39 layouts are now tests. Second reviewer: said yes to the résumé reader; their 90 made-up résumés are tests now. No real résumé file has been tried.
- **Résumé order ("Best match" with matching on):** for six made-up people, first ten each: 24 sound, 14 worth a look, 15 wrong, 7 not graded. Read the reasons, not the place in the list.
- **"Toward my goals": switched off.** It was 15 good, 4 to look at, 20 wrong, 21 not judged. A strict test then left 12 good, 5 to look at, 0 wrong and 15 not judged for the same six people, but on **twelve new people only 10 of 40 were sound and 14 were wrong**, so it had only fitted the six. I recommend keeping it hidden. One setting (`DISCOVER_GOALS`) brings it back; what people chose is kept.
- There is no percentage and no odds. The ring counts named skills.

## 8. Where it shows up (23, 24)
| Place | Research & Science | Business |
|---|---|---|
| Menu, phone bar, breadcrumbs | Yes | Yes |
| Home, first visit | "Looking for research, funding or science work?" | "Looking for customers?" |
| Home and Today, news | New in kept searches, closing soon | Leads waiting (was there) |
| Search box (Ctrl K, agencies) | Discover page, saved opportunities | Leads (was there) |
| Discover | Three panels | Three panels |
| Organization | Card with openings, fields, skills, registry entry | The lead's page |
| Save, stage, note, calendar, note to start from | Yes | On the lead |
| Delete all data | Yes | Yes |
| Emails, texts | **No. Needs your yes** | Unchanged |

Journeys that work end to end: find work, find funding, follow an organization, keep and return. Not built: answering a research request, joining a collaboration (no source).

## 9. Screens, and where I left your concept (25, 26)
`screens/`. On purpose: no match percentage (it reads as odds of being hired); "Paid only" is "States pay or award" (most silent postings are paid); filters
with no records are not drawn; the status "Verified open" is "Listed there on <day>", because that is what we know.

## 10. Accessibility, speed, security (27, 28, 29)
- **Accessibility:** three experience reviews: keyboard works throughout, lowest text contrast 6.9 to 1, no sideways scroll at any size tested, reduced motion respected, 200% text no longer overlaps on a phone. No test with a real screen reader, Safari or a real phone.
- **Speed:** on this computer, whole page from the server: 0.3 to 0.45 seconds while other programs were running (0.05 to 0.08 in an earlier quiet test, table in part 12). Search itself: median 0.11 s.
- **Security:** independent review, 0 critical, 2 high, 12 medium, 13 low; all answered in code with tests. Held from the start: sign-in, forms, owner separation,
  hostile postings, SQL, redirects, résumé privacy.

## 11. Independent reviews (30)
| Review | Verdict | After it |
|---|---|---|
| Experience 1 | 5 of 10, not ready, 35 findings | All answered |
| Science 1 | Not ready to rely on, 3 critical, 9 high | All answered |
| Security and code 1 | Fix two before it runs on a server | All answered |
| Science 2 | Not ready, 4 critical, 9 high | All answered |
| Experience 2 | 6.5 of 10 | All answered |
| Science 3 | Much better, still not safe on who may apply | R1 to R14 answered |
| Experience 3 | 7 of 10, 5 high | All answered but one, left on purpose (the thin funding card on the Business side) |
| Final check | Not yet: reading the person | F1 to F11 answered |
| Re-tests 1 to 5 | Résumé reader yes (2); search box no each time | Must-fix points answered |
| Re-test 6 | Search: no, three points. Goals: no, hide | Fixed; hidden |
| Re-test 7 | **Search box: yes, as a first version** | Its two reversed wordings fixed and checked by me, not by the tester |

## 12. Files, needs, costs (31, 33, 34)
**Changed** (small): `web/app.py`, `web/agency_routes.py`, `web/billing_routes.py`, `web/outreach_routes.py`, `web/ui_nav.py`, `crm/search.py`, `crm/today.py`, three shared templates.
**New:** `src/gambit/opportunities/` (17 files), `web/discover_*.py`, four templates, `discover.css`, `discover.js`, 26 Python test files and 1 for the page script, one benchmark script, `docs/research-science/`.
**Needs:** nothing new to install. About 40 MB of disk, 25 MB of memory, one command a day.

| Records | File | Memory | Page | With résumé order | First page after an update |
|---|---|---|---|---|---|
| 2,000 (today) | 40 MB | 25 MB | 50 ms | 77 ms | 0.2 s |
| 10,000 | 137 MB | 103 MB | 0.2 s | 0.4 s | 0.7 s |
| 100,000 | 1.3 GB | 1 GB | 1.3 s | 5 s | 10 s |
| 1,000,000 | not possible in this design | | | | |

Money: **$0 so far and $0 a month**: no AI is called, every source is free, it runs on the current server. Look at the design again before 20,000 records.
Email alerts would use the mail service Solwise has; not priced.

## 13. Tests (35)
Two full runs: 10,756 passed, 0 failed, 20 skipped, each time (main without Discover: 9,192). The second was on the final code. Page script: 4 of 4. New since the last review: `test_opportunities_steps.py`, `test_opportunities_retest6.py`.

## 14. Release gates (section 50)
| Gate | State |
|---|---|
| Only real, open postings with a link to the source | Pass |
| Every quoted fact is in the posting | Pass |
| No odds, no percentage, no claim that a person qualifies | Pass |
| Another person's data can never be seen; deletion works | Pass (independent review) |
| Pages never call out; no AI, no cost | Pass |
| Full test suite clean | Pass |
| Search good enough on new sentences | **Pass as a first version only**: about half fully right |
| Résumé order reliable | **Partly** |
| Toward my goals reliable | **Fail, so it is off** |
| Checked by a working scientist or a real user | **Not done** |
| University jobs | **None** |

## 15. Internal scorecard (section 55)
My own, out of 10, not a claim about anyone else: facts and quotes 9; privacy and safety 9; speed 8; look and use 7; search 6; résumé order 5; breadth of jobs 4; proof with real people 0.

## 16. What stands in the way (36) and what is not true yet (37)
1. **Breadth.** 62 employers, two of them 45% of the jobs, and no university. Someone after an academic lab job finds little, and the page says so.
2. **Search is uneven.** Weak on: shift words ("evening"), pay with a job type, level ("no experience" can show level II jobs), very specific small topics, and towns near a big city.
3. **No real person has used it.** Every résumé and every sentence was made up.
4. **"Toward my goals" does not work well enough** and is off.
5. NSF's CAREER award is in the list but a search for a field does not find it, because the notice names none.
6. How much of an employer's text may be stored is a question for counsel.
Not true yet: that it is better than any other product, that a scientist has checked it, or that it is complete for any field.

## 17. Decisions I made without you (38)
1. No match percentage. 2. Matching is off until the person turns it on. 3. Office, sales, security and IT roles are left out; software and engineering only when the
posting is about a science field. 4. "A person can apply" is said only when the notice or the programme itself says so. 5. University feeds are not used without
permission. 6. Alerts stay inside the app. 7. Discover is offered only on a server that has the list. 8. **Two access rules changed** in `web/billing_routes.py`, no price or
charge: staff of an agency with a plan can open Discover as they open Leads, and removing saved things stays free after a plan ends. 9. The day is California's.
10. AI labs with hundreds of roles (OpenAI, Anthropic) are not in the list, so they do not drown the rest.

## 18. What I would do next (39)
1. Release it quietly, marked as new, and watch what people type; real sentences will teach more than another made-up round.
2. Ask three to five students or postdocs to use it for ten minutes each.
3. Ask one or two universities for permission to use their job feed, and get the free USAJOBS key. Breadth matters more now than ranking.
4. Then shift words, pay with a job type, and neighbouring towns.
5. Leave "Toward my goals" off until it passes on people it was not built with.

## How to turn it on
1. You say yes to commit, a pull request and a release. 2. On the server: `python -m gambit.opportunities.sync` once (about 2,200 records; let it run in the background). The menu shows Discover as soon as the file is
there. 3. Then `sudo install -o root -g root -m 644 /opt/solwise/deploy/solwise-opportunities.cron /etc/cron.d/solwise-opportunities` (09:10 UTC each day). To turn it off: remove that file and `/data/Gambit/opportunities.db`; what people saved stays. Nothing else changes.
