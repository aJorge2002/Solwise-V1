# What was asked, what exists, and the proof (2026-12-23)

One line for each requirement of the owner's directive (sections 1 to 67). **States:** *Done* = built, with automated tests. *Checked* = done, and a
separate reviewer looked at it (`reviews/`). *Partly* = works, with the gap named. *Later* = not built, on purpose, with the reason. *Needs you* = a
key, a person or a decision only the owner can give. *Not done* = asked for, missing, no good reason yet. Phases are the directive's (sections 56 to 62).
Tests: `test_opportunities_*` = engine, `test_discover_*` = page, `tests/js/discover.test.cjs` = script.

## Product and scope
| § | Asked for | State | Proof or gap | Phase |
|---|---|---|---|---|
| 3 | What exists for me, why I qualify, how to pursue it | Checked | Search; reasons with the posting's words; "Get ready", official link, stage, note | 1 to 3 |
| 3 | Test the positioning lines, publish nothing | Later | Not tested with anyone; nothing published | 0 |
| 4 | Domains, shared intelligence, shared execution, data as layers in one app | Done | `opportunities/` package, two files, one page for both domains; no new service | 1 |
| 5, 6 | Roles, one writer per file, handover others can resume | Done | Two builders, one after the other; independent reviews in `reviews/`; `progress.md` | 0 |
| 7 | Read-only audit first, keep other work | Done | `plan.md` §1. **No test run before the first change**; main's own record is 8,945 passed on `3c133d1` | 0 |
| 8, 9 | Current competitor research and matrix | Partly | `market.md`, 20 companies from public pages. No product was tested; six could not be checked | 0 |
| 10 | Define better by outcomes | Partly | `market.md` §2 defines four; two are measured on our side only | 0, 6 |
| 11 | Research & Science everywhere it belongs, one registry | Checked | Menu, phone bar, Home (first visit and news), Today, Ctrl K search, Saved, note, Delete all data; every list reads `taxonomy.py` | 1, 4 |
| 11 | Exports | Later | Solwise exports clients' data, not lists like this; copy link and note exist | 4 |
| 11 | Settings for alerts and channels | Partly | Matching and skills yes; alert channels no (see 42) | 3, 4 |
| 12 | Employment types | Done | Job, internship, postdoc; level apart (student, postdoc, early career, faculty, experienced, lead). Faculty jobs: none, no university source | 1 |
| 12 | Research requests, consulting, collaboration | Not done | No official feed of open requests was found; the page says so when someone asks. ResearchHub has one, paid in its own token | 5 |
| 12 | Funding types | Checked | Grant, fellowship, career award, training grant, contract, prize; foundations not covered | 1 |
| 12 | Technical contracts | Partly | Research contracts on Grants.gov; SAM.gov needs a key | 1, 5 |
| 13 | Fields apart from topics, techniques, methods, tools, languages | Checked | 37 fields, about 60 skills of five kinds; narrow words ("leukemia") are kept as topics. Names follow OECD and OpenAlex usage; no formal code mapping | 1 |

## Data
| § | Asked for | State | Proof or gap | Phase |
|---|---|---|---|---|
| 14, 19 | Lasting database, official sources, register with terms | Done | `opportunities.db`; `sources.SOURCES`; `report.md` | 1 |
| 15 | Funding sources | Partly | Grants.gov (NIH, NSF, and the science category, which brings DOE, DoD, NASA, DARPA). EU portal and UKRI have open feeds, not added: few people here can apply | 1, 5 |
| 16 | Employment sources | Partly | 64 employers on five official job systems. USAJOBS needs a key. **Universities: their feeds exist, but their robots.txt refuses tools** | 1, 5 |
| 17 | Never show a paper, an award or an interest as an opening | Checked | Only published openings and notices enter | 1 |
| 18, 21, 39 | Organization facts, stable ids, no wrong merge | Partly | Card with openings, fields, skills asked for, ROR id for 52 matched by hand. No publications, labs or funded projects | 3, 5 |
| 20 | Fields to keep, facts apart from reading, unknown stays unknown | Checked | Quote beside every fact read from text; "We did not find: pay" | 1 |
| 22 | Incremental, retries, limits, isolation, safe failure | Checked | `sync.py`, `test_opportunities_robust.py`; a partial answer closes nothing | 1 |
| 23 | Lifecycle and freshness | Checked | Open, last known open, forecast, closed, with the day last seen; a job unseen for 60 days closes | 1 |

## Search and matching
| § | Asked for | State | Proof or gap | Phase |
|---|---|---|---|---|
| 24, 31 | Plain sentences, exact terms, parts you can see and remove | Checked, uneven | About half of new sentences fully right, one in ten wrong (`reviews/retest-7.md`). `query.py`, chips; "preferably remote" only orders. "Exclude" is not supported and the page says so | 1, 2 |
| 24 | Semantic search | Later | Not built: words and the registry beat a plain text search on all three question sets; no proof yet that vectors help | 6 |
| 25 | Filters with true counts, unknown counted apart | Checked | Type, level, who can apply, field, skill, state, arrangement, status, pay, no PhD, closing | 2 |
| 25 | Radius, pay range, certificates, publications, organization type | Not done | Places are matched by city, state and region; the rest is not in the data well enough | 2 |
| 26 | Résumé and CV: read, correct, remove, add, delete | Checked | Existing résumé reader (PDF, Word, text); skills, fields, degree, student level, subject, years. Not read: publications, certificates, affiliations | 3 |
| 27 | Résumé may start a search | Partly | It orders results and explains them (order: 24 sound, 15 wrong of 60); it does not fill the search box | 3 |
| 28, 29 | Eligibility apart from fit, reasons, no odds | Checked | `match.py`; six kinds of answer, quotes, no percentage | 3 |
| 30 | Toward my goals | **Built, switched off** | On twelve new people 10 of 40 next steps were sound, 14 wrong (`reviews/retest-6.md`); setting `DISCOVER_GOALS` | 3 |
| 32 | Honest empty results | Checked | Each wider search with its count; what was relaxed is said | 2 |

## Experience
| § | Asked for | State | Proof or gap | Phase |
|---|---|---|---|---|
| 33, 35 | The concept: three panels, résumé strip, switch | Checked | Deviations in `report.md` | 2 |
| 34, 37 | Craft and interaction quality | Checked | `reviews/ux-audit-1.md`, `ux-audit-2.md` | 2, 6 |
| 36 | WCAG 2.2 AA, phone to desktop | Checked | Same reviews; no test with people who use assistive tools | 2 |
| 38 | Details with source, reading and unknown apart | Checked | Four tabs | 2 |
| 40 | Journeys: work, funding, organization | Checked | Find, check, save, stage, note, calendar. Research request and collaboration: no source | 4 |
| 41 | Honest outreach | Partly | A note made only from the person's own résumé lines; nothing is sent | 4 |
| 42 | Saved searches and alerts | Partly | Kept searches, new since last look, closing soon, on Home and Today. **No email or text: needs your yes** | 4, 5 |
| 67 | Business side equal | Checked | Same three panels over leads, requests found and small-business funding; every lead action stays on the lead's page | 2, 4 |

## Business, engineering, proof
| § | Asked for | State | Proof or gap | Phase |
|---|---|---|---|---|
| 43 | Segments, first market, interview plan | Needs you | `market.md` §3, §4. **No interviews held** | 0 |
| 44, 45 | Pricing ideas, what could last | Done (as ideas) | `market.md` §5, §6. No payment code | 0 |
| 46 | Costs and scale | Done | `report.md`, measured to 100,000 records | 6 |
| 47 | Performance | Checked | `report.md`; budget met today, not at 100,000 | 6 |
| 48 | Security and privacy | Checked | `reviews/security-code-1.md`; how much posting text may be kept is a question for counsel | 6 |
| 49 | Benchmark that can be run again | Checked | `scripts/benchmark_discover.py`, three graded sets. No scientist has graded it | 6 |
| 50 | Release gates | See `report.md` | Listed with pass or fail | 6 |
| 51 | Tests first, no commit | Done | Nothing committed, pushed or deployed | all |
| 52 to 54 | Independent audits, fix, look again | Checked | `reviews/` | 6 |
| 55 | Scorecard | See `report.md` | Internal, not a claim about others | 6 |
