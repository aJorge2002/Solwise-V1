# Phase II — integration, security and benchmark (2026-12-08)

Continuation of the focus review (`../2026-12-08-outreach-focus/`). Branch `feat/integration-depth`. Not deployed.
Evidence: code review (two independent read-only audits), production aggregates (read-only), tests, and the free
benchmark (`scripts/benchmark.py`). **No paid calls were made in this phase.**

## 1. Executive summary

* The previous run's fixes are live (PR #96, #98) and healthy, but **no real customer run has used them yet** (0 new runs
  in production, cache empty, 0 errors in 24 h). Their evidence is still the n = 1 eval runs.
* The system is **two islands joined by one button**: prospecting (`outreach.db`, keyed by user) and the agency CRM
  (`crm.db`, keyed by agency) shared nothing except "Won, make them a client". Fixed the three links that matter for the
  core job: existing clients are never researched or pitched, an outreach unsubscribe becomes a CRM email opt-out on
  Won, and the website given in onboarding is not asked again.
* Security review: **no Critical or High**. Four Medium defects fixed with tests: forged inbound email driving agents (M1),
  cross-agency forged bounces and complaints (M2), ignored or double-counted card payments (M3), and a cross-site calendar
  connect (M4). One Low fixed: a failed Approve left a lead stuck.
* New free benchmark with history: critical acceptance **603/603 before → see §7 after**, plus live eval history.

## 2. Architecture and dependency map (summary; full table in the audit notes below)

```mermaid
flowchart LR
  subgraph User-keyed stores
    O[(outreach.db\nruns, prospects, drafts,\nsends, suppressions)]
    C2[(outreach_cache.db\npublic business facts)]
    B[(books/sales/balance.db)]
    W[(workspace.db)]
    D[(drafts.db\nonboarding brief)]
  end
  subgraph Agency-keyed store
    CRM[(crm.db\nclients, contacts, consents,\nmessages, agents, invoices)]
  end
  D -- website, description --> O
  O -- Won: client, contact, note,\n+ opt-out (new) --> CRM
  CRM -- current clients (new) --> O
  B --> W
  B --> Sol[Sol helper]
  CRM --> AG[Agents / AI replies]
  CRM --> RES[Results reports] --> MONEY[Invoices / resale]
  R[(reports.db\nfree report)] -. inputs only .-> O
```

Still not linked (documented, not built — would be new behaviour): outreach replies stay in Gmail, not the CRM inbox;
the free report's businesses are not imported into a run; agents do not see the outreach research brief except as a
note; business identity lives in up to five places (brief, outreach sender, agency, brand, upload label).

## 3. Verified capability inventory

| Capability | State | Evidence |
|---|---|---|
| Outreach Pro run (find → research → draft) | Works; live evals 5/5 (n = 1 each); no real-user run since the fixes | eval history, tests |
| Free client report | Works (western US) | tests, 7 production reports |
| Financial analytics + grounded explanation/chat | Works | group A 115/115 |
| Workspace advisor, plans | Works | group C |
| Agency CRM, messaging, automations, agents, AI replies | Built; flag-gated; one agency uses it | group D/S, production counts |
| Invoices / Stripe | Works; M3 fixed | money tests |
| Anywhere runs | Hidden (0/3 in eval) | eval |

## 4. Integration audit — what changed

| Gap | Before | After | Test |
|---|---|---|---|
| Runs ignored the agency's clients | A current client could be found, researched (paid) and pitched | Left out at de-duplication (name or website domain), feed says "N already your clients, left out" | `test_outreach_crm_link.py` (3) |
| Opt-outs did not cross | Won created the contact with consent "unknown" even after an outreach unsubscribe | Won records an email opt-out (`source=outreach_unsubscribe`) | 2 tests |
| Re-entering known context | Outreach asked for the website already given in onboarding | Prefilled from the onboarding brief | 1 test |

## 5. Security findings and fixes

| ID | Severity | Fixed | Change | Test |
|---|---|---|---|---|
| M1 | Medium | Yes | Inbound email matched to a contact only when DMARC passes, or (no DMARC result) DKIM passes; otherwise it waits unmatched and no agent runs. Copies with no verdicts (backfill) keep the header checks | `test_phase2_messaging_inbound.py` (4 cases) |
| M2 | Medium | Yes | An SES bounce, complaint or receipt changes only the agency whose own AWS account published the topic | inbound + providers tests |
| M3 | Medium | Yes | Any checkout Solwise started for an invoice can pay it (late bank payments); only an open invoice is paid; payments for paid or void invoices are logged for refund, never counted twice | `test_phase2_capture_money.py` (3) |
| M4 | Medium | Yes | Calendar connect needs a token from the page's own session | `test_phase2_capture_web.py` |
| L6 | Low | Yes | A failed Approve leaves the lead held and retryable | `test_outreach_crm_link.py` |
| L1–L5, L7, L8 | Low | No | AI-chosen webhook URL (saved off), webhook replay after 30-day purge, rate limits by remote address, global 41 MB body cap, shared held-import cap, two-database Won, token expiry | next cycle |

Residual risk M1: a sender who DKIM-signs with their own domain while forging a From domain that has no DMARC policy is
still matched; SES does not report DKIM alignment.

## 6. End-to-end workflow tests (fakes and demo fixtures; no real outreach, no paid calls)

| Scenario | Coverage | Result |
|---|---|---|
| A. Business intelligence (upload → validate → analytics → explanation/chat) | 6 suites | see §7 |
| B. Customer acquisition (context → find → qualify → research → draft → send → follow up → Won → CRM) | 10 suites incl. new CRM link | see §7 |
| C. Business improvement (analysis → plan → actions → results) | 5 suites | see §7 |
| D. Failure (provider down, crash mid-run, worker lease, DB race, backup, health, ledger caps) | 7 suites | see §7 |
| Security / isolation | 8 suites | see §7 |

Not testable here: real provider outages, real concurrency on the server, two real tenants in production.

## 6b. Competitive note (no new research this phase)

The phase I scan (`../2026-12-08-outreach-focus/03_COMPETITORS.md`) stands: the defensible quality is grounded reasons
and approval-first messages. This phase's integration work (never pitching current clients, honouring opt-outs across
tools) is table stakes for any CRM-attached prospecting tool and was missing.

## 7. Before and after (free benchmark, `docs/benchmarks/history.jsonl`)

| Metric | Baseline (main c103962) | After (this branch) | Notes |
|---|---|---|---|
| A business intelligence | 115/115 | 115/115 | unchanged |
| B customer acquisition | 123/123 (+1 file missing) | 130/130 | +7 integration tests |
| C business improvement | 108/108 | 108/108 | unchanged |
| D failure recovery | 105/105 | 105/105 | unchanged |
| S security / isolation | 152/152 | 224/224 | group widened (see benchmark notes) |
| Critical acceptance | 603/603 | **682/682** | |
| Full suite | 7,451 passed | **7,472 passed, 0 failed** | 6 shards |
| Regressions found during the run | — | 3 (M2 fixtures ×2, M3 "our session" rule) | caught by the full suite, fixed, groups widened |
| Production errors (24 h before) | 0 | n/a until deployed | |

Not measured: latency or cost changes (no paid runs); production behaviour of the security fixes (needs real SES/Stripe
traffic). White-label: the public page test now covers 4 brand settings × 5 page kinds (all passed; no defect found).

## 8. Cost

No change in inference cost was measured in this phase (no paid runs). Expected effect: runs no longer pay to research
existing clients (saving one brief, ≈ $0.025, per client found). Infrastructure unchanged (Lightsail $12/month).

## 11–13. Remaining debt, risks, readiness

* Production readiness for the core job: **not yet demonstrated by real use** — the gate is the founder review of 10
  leads and the 5-user validation (focus README §H).
* Debt: 3 near-identical Claude wrappers (agents, replies, describe); duplicate phone/email/HTML helpers across modules;
  two pipelines (outreach stages vs CRM opportunities); business identity in five places; `web/app.py` 1,800 lines.
* Risks: Low security items above; owner plans with no lead cap; western-US-only map data.

## 14. Next cycle (priority order)

1. Founder review + 5-user validation (no code).
2. Low security items L1, L2, L4 (small, contained).
3. One business-identity source for the agency (name, website, address) read by outreach, brand and messaging forms.
4. Collapse the three Claude wrappers into one client with per-purpose settings (less drift, one place for retries).
5. Exclude distributors from listings; more facts for no-website leads (from phase I).
