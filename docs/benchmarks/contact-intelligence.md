# Contact intelligence benchmark (2026-12-19)

Aggregate results only. Raw data, page snapshots and discovered contact details are kept outside version control
(`..\public-eval\` and `..\eval-results\` beside the worktree). The rows are 300 public Portland-area businesses in
20 categories, sampled earlier from OpenStreetMap: sample SHA-256
`7231575a664d75a9bc33f4b6ec6e3822efcdee23477dedcb9e3befd621457de2`, unchanged. The same sample was used while the
rules were developed, so this is **not an independent blind evaluation**. The denominator is always 300.

Run: `python -X utf8 scripts/benchmark_contact_intelligence.py <public-eval> <eval-results/vN-name> [--refresh]`.
`--refresh` reads public pages for new website candidates (robots.txt respected, 0.35 s between pages); without it
the run replays saved snapshots and makes no requests. Nothing is sent, drafted or queued, and no mailbox is probed.

## Baseline reproduced
Stage A/B (`scripts/replay_public_contacts.py`) and Codex's Stage C replay matched the earlier report exactly:
Stage C 67 email, 26 roles, 1 named direct email, 123 phone, 65 form, 126 any channel, 94 addresses. Two of Stage C's
findings were false positives (a hijacked bakery website and a metals company matched to a different business);
both are now rejected or held for review.

## Current result (v6, v7 and v8, after the independent reviews)
| Metric | Result |
|---|---|
| Listed websites | 213 / 300 |
| Listed websites read | 135; contacts read from 119 |
| Websites found for businesses with none or a broken one | 38 (20 confirmed, 18 likely); 6 ambiguous, 3 rejected |
| Replacement for a broken listed website | 15 (suggested only; the listed one is kept) |
| Any published email | **74 / 300 (24.7%)**, up from 67 (Stage C) |
| Same domain / other domain | 53 / 23 |
| General / department / other published / named direct | 34 / 4 / 45 / 1 |
| Named person with a stated role | 27 |
| Phone | 126 |
| Contact form | 65 |
| Any channel (email, phone or form) | 129 |
| Email on a likely (not confirmed) website, held for review | 2 |
| Addresses found / repeated across businesses | 102 / 0 |
| Email given a readable website | 63 / 119 (52.9%) |
| Median / p95 seconds per listed site | 1.5 / 11.9 |
| Requests per business | 3.35 |
| Website index | 76,298 rows, 43 MB; build and regional-scale figures in `docs/website-index.md` |

The 70% email goal is not reached: 57 businesses have no website anywhere, 54 sites were read and publish no email,
and 29 refuse robots.txt (a 403 or timeout, treated as no access).

## Failure ledger (each business once)
| Reason | Count |
|---|---|
| Email found | 74 |
| No website known | 57 |
| Site read, no email published | 54 |
| Listed site's robots.txt unavailable | 29 |
| Site unreadable or script only | 24 |
| Website found, needs review | 18 |
| Listed site DNS failed | 13 |
| Listed site HTTP error | 7 |
| Listed site disallows robots | 6 |
| Website candidates ambiguous | 6 |
| Website candidate rejected | 3 |
| Site restricts contact use | 3 |
| Other (too large, network, off site, platform) | 6 |

## Progression
| Run | Change | Confirmed sites | Email |
|---|---|---|---|
| v1 | Overture index only | 14 | 67 |
| v3 | Listed-site redirects | 16 | 68 |
| v4 | Name matching fixes | 20 | 70 |
| v5 | Cloudflare-protected addresses, page-data inboxes, brand free mailboxes | 20 | 75 |
| v6 | Review fixes: whole-word names, stricter phone/street, directory pages not confirmed, narrower page-data keys | 20 | 74 |
| v7 | Outstanding items: stale research left out of counts, profile services in search research, spelling rule from place_match, index build script. Identical to v6 on all 300 rows (the benchmark uses one fixed service) | 20 | 74 |
| v8 | End-to-end index run fixes: GeoJSON feature ids read, "A+" matches "A Plus". Identical to v7 on all 300 rows (the benchmark's extracts are flat records with the id inside; no sample name uses "+") | 20 | 74 |
| v9 | PR review fixes: a forward proves ownership only with the name in the landed title. One row changed: a listed site forwarding to another host that names the business only in its text went confirmed to likely, so its email is no longer collected automatically | 19 | 73 |

## Sources
- OpenStreetMap (ODbL), as before.
- Overture Maps Places (CDLA-Permissive-2.0, Apache-2.0 or CC0 by source; the places theme has no OSM data), kept in its
  own SQLite file (`GAMBIT_SITES_DB`) and never mixed with the OSM business list.
- Not used: Wikidata (few small businesses), paid search or enrichment APIs (not allowed), directory emails (third-party,
  would need separate review).
