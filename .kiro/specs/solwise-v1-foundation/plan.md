# Solwise V1 Foundation: audit and plan (2026-10-12)

Status: for owner approval. Nothing below the audit is built yet.

## 1. Audit: what exists today

| Spec item | State | Notes |
|---|---|---|
| CSV upload, P&L | Done | Plus Excel (.xlsx), which is implemented and tested (M11), so V1 can honestly claim it |
| Balance sheet, cash flow statement | **Missing** | Engine is P&L only (revenue, COGS, opex, other income/expense, tax). New engine work |
| Statement-type detection | Partial | P&L vs sales file is detected; balance sheet / cash flow are not |
| Periods, columns, categories, totals, units | Done | Units always asked unless the file states them; categories asked when evidence is missing |
| Messy CSV: missing values, duplicates, headers, dates, currencies, number formats, categories, conflicting totals | Mostly done | Blank/TBC = missing; exact duplicates settled from totals; fiscal/calendar asked; GBP/EUR; accounting negatives; evidence rules; conflicts reported |
| Repairable / needs clarification / blocks | Done in effect | Inferred (disclosed), question (one at a time), "We need to fix something first" |
| Plain-language corrections | Done | Technical details folded away |
| **Preserve original + correction history** | **Missing** | By design the original file is held in memory 15 min and deleted (privacy decision). Saved: canonical data + lineage to source cells, not the original bytes or a history of answers |
| **Authenticated uploads workspace-persistent** | Partial | Results persist per owner/workspace; original files do not (see above) |
| **Public demo with user uploads, no sign-in** | **Missing** | All uploads require sign-in today |
| Deterministic metrics: revenue, growth, margins, operating profit, net income, expense drivers | Done | Exact decimal, reconciled, never zero for missing |
| Liquidity / balance-sheet / cash-flow metrics | **Missing** | Needs balance sheet and cash flow support |
| Grounded AI explanation | Done | Cites metrics; fact-checker drops unmatched figures; hypotheses labelled; cost-capped ledger |
| Finding / evidence / impact / action / uncertainty structure | Partial | Findings + evidence + hypotheses + limitations exist; "business impact" and "next action" are not consistently separate fields |
| Dashboard: health overview, charts, findings, warnings, actions | Mostly done | Report page, six areas, retention, pricing |
| **AI chat grounded in the user's data** | **Missing** | New AI feature |
| Plain-English term explanations, asking for more documents | Partial | "What to upload next" exists; no glossary/explanations of terms |
| Auth + workspace isolation | Done | Supabase sign-in, persistent hashed sessions, owner-scoped stores, isolation tests |
| File type/size validation, safe parsing | Done | Content-sniffed types, size caps, hostile-file tests, no macros/DOCTYPE |
| Prompt-injection protection | Done | Labels passed as untrusted data, no file text to the sales AI, output grounding |
| AI cost controls, rate limits | Done | Per-owner/app caps, credits, 20/h 60/day uploads. Groq free plan ~1 explanation/min (plan upgrade needed) |
| Cross-user leakage | Done | Isolation tests; shared files hold no account data |
| Git commits | **Not possible** | This folder has no git repository (handoff copy of M4.3 8528aaa) |
| Not yet live-safe | Open | Waitress (production server) and privacy page await approval |

## 2. Proposed V1 work, smallest first

### A. No approval needed (polish of existing features), about 1 session
1. Every finding shows the five parts the spec asks for: finding, evidence, business impact (in money where the engine has it), next action, uncertainty. Mostly re-arranging fields that already exist.
2. Plain-English explanations of the terms on the report (gross margin, operating profit, net revenue...): a fixed, written glossary shown on hover/tap, no AI.
3. Findings' evidence shows the owner's own cells (B7) instead of converted-file rows ("csv:row 104").
4. End-to-end verification pass (desktop + phone) and a written V1 readiness report.

### B. Needs your approval (each is new storage, engine, AI or auth work)

| # | Item | Why it needs you | My recommendation |
|---|---|---|---|
| D1 | **Keep the original file and a correction history** | Reverses the "file deleted after 15 minutes" privacy decision; new storage of raw files | **Store the correction history (your answers, inferred lines, exclusions) with each report; do not keep the raw file.** The history plus the existing cell-level lineage makes every number traceable without holding customers' raw data |
| D2 | **Public demo uploads without sign-in** | Anonymous users, abuse/cost risk | **Yes, but analysis only, nothing saved, no AI, held in memory 15 min, rate-limited per IP.** AI stays for signed-in owners |
| D3 | **Balance sheet and cash flow statements** | Engine redesign (new statement types, new metrics: current ratio, cash runway, operating cash flow) | **Yes, as V1 part 2:** balance sheet first (liquidity), then cash flow. Spec first, its own approval |
| D4 | **Grounded AI chat** | New AI feature, cost, prompt-injection surface | **Yes, narrow:** questions about the owner's own report only; answers cite metric references and pass the same fact-checker; same credits/caps; refuses outside the data |
| D5 | **Groq plan upgrade + Waitress + privacy page** | Paid plan, new dependency | **Yes before inviting anyone** |

### C. Order
A (now) -> D5 -> D1 -> D2 -> D4 -> D3 (spec, then build) -> readiness report.

## 3. Not in V1
Bank feeds, PDFs, forecasting beyond what exists, multi-user teams (V2+).
