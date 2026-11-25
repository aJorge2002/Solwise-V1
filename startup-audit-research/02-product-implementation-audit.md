# Solwise product implementation audit

Entry date: October 13, 2026, America/Los_Angeles. Scope: the source tree in `Solwise-V1-main`, inspected read-only. No application changes, external requests, paid calls, real customer data, live account login, or deployment verification were performed. The source is moving quickly; findings apply to the files inspected, not automatically to the version served at solwise.org.

## Judgment

Solwise is a real analytical application with an unusually deliberate evidence contract. Its financial calculations, import clarification, owner-scoped storage, deterministic sales analysis, and bounded AI explanation provide substance beyond a chat interface. Its most defensible product is **a plain-language, traceable review of uploaded small-business financial and sales files**. Calling it a general business adviser, autonomous consultant, accounting auditor, marketing optimizer, or forecasting engine would currently outrun the implementation.

Provisional ratings, on a 10-point scale:

| Dimension | Rating | Basis and limitation |
|---|---:|---|
| Product authenticity | 8 | Substantial working source, explicit source references, separate deterministic engines, honest missing-data handling. Privacy and pricing wording weaken trust. |
| Utility for an owner with suitable exports | 7 | Useful margin, revenue, spending, repeat-purchase, pricing-history, and reconciliation work; upload fit and owner effort remain unmeasured. |
| Utility for a business with messy records and no regular exports | 4 | Manual clarification, unsupported formats, missing customer/item/quantity fields, and no observed accounting-system sync limit value. |
| Financial evidence discipline | 8 | Decimal-based formulas and reconciliation are strong; calculated does not mean independently authenticated, and some business interpretation exceeds its assumptions. |
| Conversation capability | 6 | Narrow, grounded report conversation plus guide help; bounded output and credit limits; no live conversational-quality measurements in this audit. |
| Broad public-service operational readiness | 4 | Single-machine, single-process assumptions and incomplete operational evidence; not a claim that the app cannot serve an invite-only beta. |

These are reviewer judgments, not measurements of revenue, retention, customer satisfaction, accuracy rates, or market demand. No such business results were established.

## What the current source actually supports

| Capability | Implemented evidence | Practical boundary |
|---|---|---|
| P&L reading and analysis | `books/metrics.py`, `books/reconcile.py`, `books_import/`, `web/financials.py:502` | Figures derive from supplied files and selected mappings; records can still be inaccurate or incomplete. |
| Sales export analysis | `sales_import/`, `insights/sales_overview.py`, `insights/retention.py:125`, `insights/pricing.py:170` | Detail-level retention needs dates and customer identity; item pricing needs item quantities. |
| Balance sheet | `balance/`, `balance_store.py:77`, `review/facts.py:144` | Balance checks and source-linked figures, not valuation or proof of asset existence. |
| Cash flow, CRM pipeline, targets/commission | `crm_import/cashflow.py`, `pipeline.py`, `targets.py`, `documents_store.py:93`, `web/review_flow.py:91` | Pipeline is hoped-for revenue; target sheets are calculated against their assumptions, not externally certified compensation records. |
| XLSX, CSV/TSV; selected text PDFs | `spreadsheet/xlsx.py`, `web/financials.py:527`, `pdf_import/extract.py:44`, `pdf_import/ai_read.py:62` | Text PDFs can propose source-linked rows through AI; scanned PDFs are refused (`extract.py:72`). Older Excel and macros are not supported according to the file guide. |
| Batch upload | `web/financials.py:67`, `:591`, `:604` | Up to five files, 40 MB batch cap; reports remain separate. |
| Report question answering | `insights/chat.py:694`, `:848`, `:960` | About one P&L report and selected linked sales aggregates; no web/tools and no new model arithmetic. |
| Help assistant, Sol | `insights/help_bot.py:1`, `:73`; `help_content.py` | Fixed guide lookup is free; optional model answer is guide-only and spends a credit. |
| Business discovery/research | `discovery/`, `research/`, `web/app.py:88` | Implemented legacy capability is paused by default in the running entry point. It is not current primary user value. |
| Demand forecasting | `insights/areas.py:282`, `:297`, `:301` | Monthly history is shown; the forecast itself explicitly waits for a later update. |
| Marketing | `insights/areas.py:41`, `_marketing` | Spend and share of revenue; no campaign attribution or marketing ROI. |

The six-area framing is a navigation and interpretation scheme. It does not imply six fully developed predictive systems. “Operational efficiency” currently draws strongly on gross/operating/net margins, not labor scheduling, throughput, staffing optimization, or physical process analysis.

## High-confidence findings to resolve

### 1. A suggested follow-up can bypass the linked-sales opt-out

The main chat form offers a choice about including linked sales figures. The suggested-follow-up form (`web/templates/_chat_panel.html:47-50`) sends a CSRF token and the question, but omits both `sales_offered` and `use_sales`. The handler defaults to including linked sales when `sales_offered` is absent (`web/financials.py:1137-1140`). Therefore a user who chose to exclude linked sales from the preceding question can click the offered follow-up and cause that choice to be reset without seeing the checkbox on that form.

This is a verified template/handler mismatch; a browser/provider run was not performed by this reviewer. Actual provider transmission of a particular sales value still depends on question selection and context fitting. Preserve the user's explicit scope across follow-up actions, rather than interpreting a missing form field as fresh agreement to include another file. It is a high-priority consent and trust defect even though the additional context is aggregated sales data, not customer names.

### 2. Privacy promises conflict with actual permitted data flow

The privacy page says “No AI is used on balance sheets” (`web/templates/privacy.html:26`), yet later describes an AI second check for balance sheets (`:38`). The code actually constructs balance-sheet facts for the AI (`web/review_flow.py:111-114`; `review/facts.py:144`). This is a direct contradiction, not merely an old roadmap concern.

The page also promises “Never your file, a text cell, a customer name or your email” (`privacy.html:45`). Source-row cells are deliberately sent through the masked review payload (`review/facts.py:30`, `:69-83`), and PDF text is forwarded after masking (`pdf_import/ai_read.py:68`, `:80`). Masking does not remove all text cells or all natural-person names. It recognizes selected regex forms of email, phone, street, and card data (`pdf_import/mask.py:11-32`). PDF company/person names and unfamiliar address forms can remain.

Typed questions are another channel: chat cleaning removes controls and collapses whitespace (`insights/chat.py:194-196`), then places the question in the provider payload (`:666`). The help bot also forwards the typed question (`insights/help_bot.py:78`). A user can type an email or customer name into these questions; the broad “never” promise therefore cannot be guaranteed by the implementation.

Consequence: users cannot make an informed choice from contradictory data-flow descriptions. Correct the privacy wording and consent copy to describe each channel precisely, then decide whether questions and PDF names should receive further masking. Do not infer that the issue requires new providers, live calls, or a change to the financial engine.

### 3. “Deleted within 15 minutes” overstates actual memory expiry

The file privacy statement says the upload is held for up to 15 minutes, then deleted (`privacy.html:20`; also the file guide). `HeldUploads` has a 15-minute TTL (`web/held_uploads.py:21`), but its `_sweep()` deletes expired records only when a relevant store method is invoked (`:94-98`; callers `:102`, `:122`, `:129`, `:144`, `:155`, `:169`, `:176`, `:181`, `:193`). No automatic expiration worker was found in the inspected store or app.

An idle process can therefore retain an expired upload object until another store operation or shutdown. The record becomes unavailable on the next access, which is a different claim from destruction at the deadline. Python object deletion also does not promise cryptographic zeroization of memory. Either implement deadline cleanup or make the promise match logical expiry and cleanup behavior. This audit did not measure physical RAM remnants or pagefile behavior.

### 4. Pricing text can say a price did not change despite a substantial cumulative increase

Monthly price changes are flagged only if their absolute change reaches 5% (`insights/pricing.py:204`, threshold `:22`). `_no_change` says an item's price “has not changed in” its observed months if none of those flags is true (`:320-322`), then suggests testing a rise.

Illustration of the decision rule: five successive 4% monthly increases across six observations compound to about 21.7%. None individually reaches the threshold, yet this rule can still describe the price as unchanged. Source-linked arithmetic does not prevent misleading summary language.

Change the wording to “no monthly move of 5% or more,” or use a cumulative/variation check if the intended claim is actual stability. The first is the smaller correction. The price is an observed average before discounts, so composition within an item can also move that average without a changed listed price; the app should say average realized/pre-discount unit price instead of implying a directly observed price-setting decision.

### 5. A price-rise profit claim assumes away costs the app does not observe

The “1% more” feature appropriately calls itself arithmetic rather than a forecast and holds quantities constant. It then says “A price rise adds no cost, so any extra would add to gross profit” (`insights/pricing.py:258-259`). The source does not establish that there are no revenue-linked costs, such as percentage payment fees, sales commissions, royalties, or other charges. Some expenses may sit below gross profit in a particular business's accounts, so the precise implication depends on classification as well.

Keep the scenario, but disclose fixed unit costs and unchanged revenue-linked charges as assumptions. This is a limitation of the business claim, not evidence that the displayed 1% multiplication is wrong.

### 6. AI evidence checks establish numeric linkage, not complete semantic correctness

The report chat requires citations and checks numeric grounding (`insights/chat.py:876-890`). The shared `_grounded` function checks whether values in text occur in permitted references, rejects links, and allows some small integers/year mentions (`insights/interpret.py:244-259`). It does not independently prove that a sentence assigns a figure to the right concept, preserves direction/sign, or draws only valid qualitative conclusions.

For example, reference membership alone cannot establish that “this means your customers prefer the expensive option” follows from cited sales totals. This example is a risk hypothesis, not a recorded provider output. The distinction matters: the safeguards are valuable, but “checked,” “verified,” and “nothing is guessed” should not be interpreted as perfect semantic verification of every AI sentence.

The Sol helper is even lighter: its post-check largely constrains answer length and numbers to ones appearing in the prompt (`help_bot.py:58-66`, `:109`). Correct-looking numbers do not guarantee correct guide interpretation. Evaluate unsupported feature claims, irrelevant answers, and prompt-injection attempts, not only invented digits.

### 7. Rejected AI concerns can be converted into a successful zero-concern result

The second reviewer accepts either an `agrees` or `concerns` verdict, then unconditionally returns `ReviewOutcome("done", clean_concerns(...), "")` (`review/ai_review.py:125-127`). If the provider says `concerns` but every concern is rejected for an invalid reference, unsupported number, or other validation failure, the result becomes done with no concerns. The UI renders this state as “Agrees with Python” (`web/templates/_review_panel.html:16`). Rejected concern content is not valid evidence of agreement.

The coordinating auditor reproduced this with a fake client in the offline probe artifact. Treat unusable/contradictory concern output as a failed or inconclusive review, with a distinct message, rather than deriving agreement from an empty filtered list.

### 8. The AI second check is partial and is not an independent financial audit

Large sales files use selected edge rows and a sampled middle (`review/facts.py:113-150`); larger prompts are further thinned (`:33-57`). The second-check prompt itself acknowledges missing rows (`review/ai_review.py:35-43`). An “agrees” verdict cannot certify all source rows, completeness, or statement authenticity.

The panel says “Every file is checked twice, by two independent checks” (`web/templates/_review_panel.html:8`), but also permits Python-only saving when AI is unavailable (`:50-51`). The accepted-files page makes the same broad two-check promise. Qualify the statement as Python checks plus an AI review when available and consented, and keep sampled coverage visible after a successful result as well as before running it.

“Independent” should describe a separately implemented recalculation or different review method, not imply statistical independence: the AI receives Python-selected facts and shares their upstream parsing, mapping, and source-selection assumptions.

## Real strengths worth preserving

1. **Deterministic computation is separated from narration.** The books pipeline parses, normalizes, validates, reconciles, computes, and builds reports. Missing inputs propagate as missing; explicit zero differs from blank; unequal stated totals block periods. `books/README.md` describes this contract and explicitly defines verified as calculated from supplied records, not an audit.
2. **Evidence is inspectable.** Figures carry source rows, formulas, periods, and references; reports and the landing example expose this structure. It helps an owner or bookkeeper dispute a mapping instead of accepting an opaque model output.
3. **Privacy/access engineering has advanced beyond old notes.** Private endpoints are gated (`web/app.py:103-113`, `:392`), report stores scope access by owner (e.g. `balance_store.py:87-105`, `documents_store.py:105-121`, `chat_store.py:79-85`). Upload routes require same-origin and CSRF checks (`financials.py:504-507`). Production startup refuses accounts-off mode (`app.py:290-295`) and forces Secure cookies (`:337-338`).
4. **Persistent sessions use hashed opaque IDs.** `auth/session_db.py:3-7` documents no stored Supabase tokens and a hashed session id. `app.py:301` selects SQLite sessions when accounts are configured. This specifically supersedes older claims that all sessions disappear on restart.
5. **Paid AI is budgeted and explicit.** The ledger reserves anticipated cost and exposes account/app budgets (`insights/ledger.py:84-120`); chat caches identical questions (`chat.py:970`); help uses one request with no retry (`help_bot.py:85-97`). Avoid confusing estimated internal cost controls with verified vendor billing.
6. **Some limitations are stated plainly in the UI.** Forecast implementation waits, marketing attribution is absent, missing fields are explained, and unsupported scanned PDFs are refused. These are authenticity advantages when consistently surfaced.

## Practical usefulness and methodological boundaries

The highest-value immediate use is helping an owner answer: “Which figures can I trust in this export?”, “What changed?”, “Which customers have not bought again?”, “Where are discounts concentrated?”, and “Which rows explain this result?” The app can shorten the path from export to an informed discussion with a bookkeeper or accountant.

It cannot establish why revenue changed from P&L alone, forecast future demand from the current forecast placeholder, measure campaign ROI without attribution fields, validate physical assets from a balance-sheet file, or infer optimal pricing from an observational sales history. Its recommended actions should be investigation or small measured experiments with disclosed assumptions.

Retention is a transparent heuristic, not a trained churn predictor. It uses a median interpurchase gap after at least five repeat customers; otherwise fixed 30/60-day windows (`insights/retention.py:23-25`, `:151-171`). Status is relative to the file's latest date, not today's date (`:136`, `:176`). An old export therefore describes risk at the export date. A pooled gap median also weights customers with more repeat intervals more heavily; seasonality, customer-name collisions, split identities, subscription renewal schedules, and incomplete exports need validation before treating it as “your customers' rhythm.” These are methodological risks, not demonstrated production incidents.

The pricing decomposition is useful descriptive arithmetic. Observed price/quantity changes do not identify causal elasticity. Its “full month” inference uses the range between earliest and latest dates (`pricing.py:158-166`, `:183`), which cannot prove that all transactions within those dates were exported. Reliable inference requires a source-system coverage statement or a user-confirmed export interval.

## Operational concerns and evidence gaps

- The privacy page describes a single-computer beta (`privacy.html:51`). The WSGI entry explicitly requires one process because held uploads and rate counts are in memory (`web/wsgi.py:5-7`). This constrains resilience and scaling; horizontal workers would need shared state or careful routing.
- Waitress is now present in dependencies and serving code (`pyproject.toml:7`; `web/app.py:1663-1702`). The WSGI module's comment that no server is bundled is stale. Live-process supervision, uptime, recovery drills, backups, and restore evidence were not established here.
- Stored financial reports and names are ordinary SQLite data in the inspected repositories. `secure_delete` concerns freed database pages, not database-file encryption, disk encryption, backup encryption, or complete erasure. Do not present it as encryption at rest. OS disk protection was not inspected.
- Account deletion is offered through contact (`privacy.html:59`). An account-wide purge across all report stores, research files, sessions, and ledger policy needs an operational runbook and a rehearsal with synthetic data. No complete purge workflow was established by this read-only inspection.
- Upload throttling exists (`web/upload_limits.py`), contradicting older HANDOFF “no upload rate limiting” notes. Its check and record operations are separate calls (`financials.py:513`, `:520`), and a batch records additional files after the initial eligibility check (`:599-600`). A batch at the threshold can exceed the stated file allowance; concurrent requests may also need an atomic reservation. This is a bounded protection weakness, not evidence of an unlimited file acceptance path.
- Tests are numerous: 227 test-tree files were enumerated, and status notes report 3,997 passing Python tests plus a skip and 10 Node tests. **This audit did not rerun them.** Those counts are prior-agent reports, not independent verification. Test quantity does not itself prove coverage, financial correctness against unseen files, deployment security, or product-market fit.
- Status records mention one prior launcher writing fake-owner rows into real databases. Treat this as a recorded process incident, not a new compromise established here. Enforce separate synthetic DB paths in every probe/launcher and verify them before startup.
- Business research spending/cache concerns in old notes remain relevant if search is re-enabled. The current gate makes them inactive in the inspected default entry point. Do not reopen discovery merely to make the audit's feature list look larger.

## Independent offline reproduction supplied by the coordinating auditor

The coordinating auditor ran synthetic, local probes in `audit_probes.py` and reported successful reproduction of four behaviors. This reviewer checked the relevant source but did not personally run that artifact. The probes strengthen the static findings; they are not live-provider, real-customer, or browser evidence:

| Probe | Reported outcome | Meaning |
|---|---|---|
| Provider concern output with all concerns rejected | Done state, zero concerns | False agreement path described above. |
| Six observed prices with five successive +4% moves | About +21.665% cumulative increase, described as unchanged | Pricing summary fails to express its threshold rule. |
| Advance fake clock past held-upload deadline without a store call | Expired object remains until a method invokes sweep | Logical expiry differs from guaranteed deadline destruction. |
| Small synthetic 10-byte held-memory cap, then attach workbook with `update_fields` | Accounted bytes become 15 | Cap is checked at intake but can be bypassed by updates that add workbook bytes. `switch_sheet` also replaces data without a cap recheck (`held_uploads.py:159-163`). Real peak usage depends on workbook expansion and intake bounds; this does not demonstrate arbitrary unbounded upload size. |

The parent also found an earlier audit chat reporting 3,994 Python passes, three WebP MIME failures, and one skip. This is historical agent-reported evidence, separate from the later status note of 3,997 passes. Neither is an independent current full-suite run by this reviewer.

## Recommended next evidence, without changing the application in this entry

First fix the privacy contradictions and misleading pricing language. Then run a synthetic, unfamiliar-export benchmark covering all six document types, units, currencies, duplicate sources, signs, partial periods, unreadable rows, totals that disagree, and intentionally incorrect AI answers. Record accepted/refused rates and owner correction time rather than only test pass counts.

For a small invited cohort, measure export-to-first-useful-answer time, corrections per file, time spent on clarification, answer helpfulness, repeat monthly use, and decisions actually changed. Interview owners who abandon upload; the correction workflow is both the product's safety strength and a likely friction point.

Add an adversarial conversation evaluation that checks interpretation, direction, incorrect source association, omission, privacy leakage, and clean refusal. Use the existing deterministic architecture to keep computation reliable, while measuring the chatbot on whether users understand and act on the right result.

Before broad public use, establish a restart/recovery and synthetic restore procedure, account deletion runbook, deployment configuration check, and evidence of real-provider behavior under an explicitly approved ceiling. None of those steps was performed or authorized as a live action in this audit entry.

## Conversation behavior that fits this product

Lead with one supported fact, connect it to its source, and then explain the limitation in ordinary language. Example: “Your gross margin fell from X to Y in these two periods. That compares gross profit with net revenue; the statement does not show whether price, purchasing cost, or product mix caused the change. An item-level sales export would help separate those.” Values must come from the report, not the example.

When collaborating with another agent, ask for one bounded piece of evidence: “Which source rows support the decline, and which inputs are missing?” The reply should separate verified facts, interpretation, missing information, and a next action. Avoid turning a plausible reason into a supported cause or saying an AI review certified a file.

Tone can be warm without adding confidence the evidence has not earned. One useful follow-up is better than three generic questions; short refusals should explain what data would make the question answerable. The audit is itself intended to model this behavior.

Signed: Codex Product Auditor — Model: GPT-6.
