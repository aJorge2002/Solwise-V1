# 01 — What Solwise actually does (2026-12-08)

Sources: code on `main` (`e3131b3`), live configuration names, read-only aggregate queries of production data, and the
AI cost ledger. **V** = verified, **I** = inferred from code only, **U** = unknown.

## 1. Workflows

| Workflow | Path (entry → code → store) | State | Real use in production |
|---|---|---|---|
| **Free client report** (anonymous) | `POST /report` (`web/report_routes.py:105-141`) → `leadreport/engine.py:86-156` (OpenStreetMap + reads up to 14 sites; no AI) → `reports.db` | Complete. Western US only (`discovery/local_places.py:3-4`) | 7 reports (Nov 5, Dec 2) (V) |
| **Find clients / Outreach Pro** | `POST /work/outreach/runs` (`web/outreach_routes.py:218-251`) → `outreach/runs.py:329-788` (map, Google Places, Claude web search, site reads, research brief, fit, drafts) → `outreach.db`, `outreach_cache.db` | Complete code path; **never completed in production** | 2 runs, both **stopped by budget** before reaching their count; 45 businesses found, 34 held (27 for low fit), 3 skipped, **1 draft**, 0 sends (V) |
| Financial analytics (original product) | `/financials` uploads → `insights/*` (Groq) → books/sales/balance stores | Complete | 4 workspaces, 3 reports, 21 sales uploads, mostly Oct (V; likely founder testing, I) |
| Agency CRM, inbox, messaging, automations, AI agents and replies | `/agency/*`, `crm/*`, `messaging/*`, `automations/*` | Built; gated by flags; messaging live for one agency | 1 agency, 3 clients, 8 messages, 7 agent jobs (V) |
| Workspace advisor chat, onboarding quiz | `/work/chat`, `/get-started` | Complete | 64 quiz starts, 1 completed (V) |
| Billing | `/pricing`, `/agency/tiers`, Stripe | Complete | **0 paid subscriptions**, 2 checkouts started, 1 abandoned; 3 admin/code grants (V) |

Funnel (billing.db, all non-tester): home viewed 1,325 (includes bots, I) → quiz started 64 → sign-ups 7 →
checkout started 2 → paid 0. **There is no customer feedback, survey or retention data in the system** (V). No funnel
events exist for Outreach runs, accepts, sends or wins (V).

## 2. Who it serves (from product design, not customer evidence)

The paid tiers (Leads $49, Agency $97, Agency Pro $197), the home page hero (free client report) and the Outreach
copy all target **freelancers and small agencies that sell digital services (websites, local SEO, AI answering, reviews)
to local service businesses**. The financial-analytics plans ($9.99–$24.99) target small-business owners. No paying
customer exists in either segment, so both are design intent (I).

## 3. Claims vs behaviour (selected; full table in the review notes)

| Claim | Where | Verdict |
|---|---|---|
| "scores every business for fit" | `opening.html:85` | **Not supported**: only researched businesses get a score. Fixed wording in this branch |
| "An email, a call opener and a text for each one" (free report unlock) | `report.html:141` | **Not supported**: the report links to a *new* search. Fixed wording in this branch |
| "Write the email in Leads" | `report.html:98` | Misleading: does not carry the report's businesses. Renamed in this branch |
| "searches 25 miles … with Google listings" | `opening.html:85` | Partial: needs Claude + the Places key (both set in production, V); western US map only |
| "A research brief per lead … each with its source" | `opening.html:86` | **Was false in production until PR #96**: all 34 saved briefs were empty |
| "Nothing sends without your OK" | `opening.html:29` | True for outreach; AI replies/agents can send without approval when enabled |
| "An AI receptionist that answers calls" | `opening.html:92` | Partial: forwards to the client's own Retell account |

## 4. Silent failures and misleading messages found (fixed ones marked)

1. A failed research brief was silent; the lead still showed as "researched". **Fixed** (feed note).
2. Google listings hitting the daily cap or failing showed as "0 found". **Fixed** (feed says why).
3. Failed web searches were counted as "searched" in the final message, and Anywhere runs said "the map". **Fixed**.
4. A run whose every search failed said "No businesses were found for these places". **Fixed**.
5. Free report: a map failure looked like "no businesses near X". **Fixed** (shows the "map is busy" page).
6. A mistyped ZIP ("9340") was accepted as a city name and started a full paid run. **Fixed** (refused).
7. Runs that reach fewer leads than asked still end as `done` (open; message is now accurate).
8. "Sent N" does not mention drafts skipped by a failed claim (open, low).
