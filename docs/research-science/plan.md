# Research & Science: baseline, evidence, design and phases (2026-12-23)

Branch `feat/research-science`, worktree `.worktrees/research-science`, cut from `fc922c9` (main, after the Leads redesign #172).
Brief: the owner's master directive (parts I to XIV and section 67). Nothing is committed, pushed, deployed or paid for.

## 1. What exists (read from the code)
| Capability | State | Use here |
|---|---|---|
| Résumé paste, PDF and Word reading, exact excerpts (`outreach/resume_*`) | Operational, tested | Reused as the only résumé engine |
| Résumé qualifications (skills, degree, fields) | Missing | New, read from the saved résumé, never sent anywhere |
| Posted requests: 11 sources, evidence rules (`proposal_sources`) | Operational; read on a press, no lasting catalogue | Kept. Pattern reused (quotes, unknown stays unknown) |
| Opportunity record, database, filters, facets | Missing | New |
| Local meaning model (MiniLM, `proposal_semantic`) | Implemented; optional install | Later, only if it beats words on the benchmark |
| US business list, 8.9M rows (`business_list`) | Operational | Pattern reused: a file built offline, pages only read it |
| Leads area: one tab bar, list, lead page (#172) | Operational; just redesigned | Not touched. It is the Business side |
| Saved searches and alerts for opportunities | Missing | Later |
| Owner isolation, CSRF, no-store, Delete all data | Operational | Followed |

Rules that bind this work: pages never call out; evidence or nothing; no new dependency without reason; owner data scoped.

## 2. Sources (checked live 2026-12-23)
| Source | Access | Terms | Decision |
|---|---|---|---|
| Grants.gov `search2`, `fetchOpportunity` | No key, 200 | Use allowed; a set notice must be shown; must not imply endorsement | **Approved**, notice on the page |
| Greenhouse Job Board API | No key, 200 | Public published jobs | **Approved with restrictions**: short quotes, link to the posting |
| Lever Postings API | No key, 200 | "published" postings are publicly viewable | Same |
| Ashby public job posting API | No key, 200 | Public listed jobs | Same |
| USAJOBS | 401 without a key | Free key on request; data tied to the registered company | **Needs credentials** (owner) |
| SAM.gov opportunities | Key | not read | **Needs credentials** (owner) |
| SBIR.gov API | 403 | not read | **Deferred** (its grants also reach Grants.gov) |
| NIH Guide, NSF feeds | 200 | public | **Deferred**: same grants as Grants.gov |
| ROR, OpenAlex | 200 | OpenAlex now has a small free daily budget | **Deferred** to organization pages |
| EURAXESS, ResearchHub, university portals | not verified | not read | **Deferred** |
| Nature Careers, LinkedIn, Handshake | site only | no feed found | **Rejected** for collection |

Open legal question for counsel: how much of an employer's posting may be stored for search. Until answered we show short quotes.

**Fact that shapes the product:** of 1,354 open or forecast Grants.gov listings, 14 name individuals as eligible.

## 3. Competitors (public pages, 2026-12-23; no product was tested)
| Company | What it does | Price found | Gap it leaves |
|---|---|---|---|
| Instrumentl (YC 2016) | Grant finding and tracking, now for teams | about $299 a month, sources differ | Price; no jobs |
| Pivot-RP, GrantForward | Funding search sold to universities | not public | No access outside an institution; no jobs |
| Jobright, Simplify | Job match and autofill | about $40 a month (third party) | No funding; score with no cited reason |
| Handshake, Mercor | Student network; expert work for AI labs | free to workers | Own marketplace only |
| Nature Careers, EURAXESS | Science job boards | free to search | Discipline filters; no résumé fit found |
| Science Exchange | Buying lab services | not public | Buyer side, not for a person looking |

Hypotheses to test, not claims: (a) jobs and funding in one search, (b) eligibility quoted from the source, (c) honest "not stated".

## 4. First users (hypothesis)
Interdisciplinary early-career people: undergraduates and recent graduates with programming or maths moving into biology and AI
research. Reachable, frequent need, free data covers them. Unproven: willingness to pay. Likely payer: a university programme or
career office. Next step is 8 to 10 interviews; **none have been held**. Pricing: free discovery first; test a paid tier after.

## 5. Design
Two files. `opportunities.db`: public catalogue, built by a command, read only by pages. `discover.db`: each owner's saved
items and matching choices. Package `gambit/opportunities/`:
`taxonomy` (one registry of fields, skills, types, filters) -> `tagging` (finds them in text, keeps the quote) ->
`sources` (one adapter each) -> `catalog` (store, history, status) -> `search` (filters, counts, ranking) ->
`query` (reads a sentence into removable chips) -> `profile` + `match` (résumé and reasons). Page `/work/discover`.

Approaches weighed: (a) extend `proposal_*`: rejected, those records require an email, a budget and a buyer. (b) A vector
database: rejected, a few thousand records and exact scientific words. (c) **Chosen:** SQLite with full text search and tags.

Deviations from the concept image, on purpose:
- **No match percentage.** The ring counts named skills your résumé shows ("4 of 6"). A percentage reads as odds of being hired.
- **"Paid only" is "States pay or award".** Most postings that omit pay are not unpaid.
- **Counts come from real records;** a filter with no records is not drawn.
- **Business opens Find buyers.** Same switch on both pages. The three panel Business page is phase 2.

## 6. Phases
| Phase | Requirements (directive sections) |
|---|---|
| 1 now | 11 to 14, 19, 20, 22, 23 (taxonomy, sources, catalogue, lifecycle); 24, 25, 31, 32 (search); 26 to 30 (résumé fit, aims) in a first form; 33, 35 to 38 (page); 48 |
| 2 next | 67 Business in the same three panels; 42 saved searches and alerts; 41 research outreach; 40 tracking |
| 3 | 18, 21, 39 organization pages (ROR); 16 USAJOBS; 17 research requests; 49 benchmark judged by a person |
| Needs you | keys (USAJOBS, SAM.gov), interviews (43), pricing (44), counsel on posting text, release |
