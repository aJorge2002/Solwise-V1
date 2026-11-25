# Solwise: independent startup assessment

Entry date: October 13, 2026, America/Los_Angeles.

## Verdict

**6/10 overall at its present stage: a credible early financial review product with a worthwhile trust philosophy, substantial implementation, and unproven commercial demand.** Continue with a narrow, measured beta after addressing the trust defects. Evidence does not justify marketing it as an autonomous CFO or a certified financial audit.

Its best promise is: **“Understand your business exports, check how they were read, and see the evidence behind each finding.”** This is practical for an owner who receives spreadsheets from a bookkeeper and cannot easily translate them into useful questions. Solwise can save arithmetic, preparation, and explanation effort. Those savings have not yet been measured with independent users.

It has more substance than a thin model interface. Financial computation is predominantly deterministic Python, import ambiguity is exposed, missing values stay distinct from zero, statements are checked against their components, and AI operates on bounded evidence. That does not guarantee that the books, parser classifications, or AI wording are correct.

## Ratings and their meaning

These are qualitative reviewer judgments on a ten-point scale, not measured accuracy percentages, investment advice, or an averaged benchmark. Ten means compelling, demonstrated performance for the intended workflow. Five means plausible but materially incomplete or unverified. Unknown stays unknown.

| Dimension | Rating | Reason |
|---|---:|---|
| Engineering substance / authenticity | 8 | Real importers, engines, stores, owner scoping, evidence surfaces and cost controls. Local source substantiates a working product design. |
| Consistency of public claims | 4 | Landing, owner page, README and privacy statements describe conflicting capabilities and data handling. |
| Realistic near-term usefulness | 7 | Historical financial review and transparent correction are useful; real-user time savings and repeated use remain unmeasured. |
| Trust and evidence architecture | 7 | Strong numerical separation and explicit unknowns; semantic validation and failed-review handling weaken the promise. |
| Conversation experience | 6 | Bounded report chat and helpful next steps, but short context, narrow scope and an inconsistent sales opt-out flow. |
| Current differentiation | 5 | Evidence-led messy-file review is plausible; generic analysis/chat overlaps heavily with incumbents. |
| Operational readiness | 4 | Production safeguards exist, but single-computer operation, unresolved trust issues and incomplete end-to-end verification limit confidence. |
| Commercial validation | Unknown | No paid-user, retention, acquisition, interview or willingness-to-pay evidence supplied. |

The 6/10 overall rating weights trust defects and commercial uncertainty heavily. It is not the arithmetic mean of the table. Architecture merits confidence; market fit does not yet have evidence.

## What the product actually is

Current launcher behavior is a private financial/document review workflow: upload, clarify, check, save, explore, and ask about a P&L. Prospect discovery remains in the code but is paused in the normal launcher (`web/app.py:88,1682`). The visible Solwise brand and internal Gambit names reflect an evolving project; they are not evidence of deception. The stale README is nevertheless a real onboarding and auditability problem.

| Capability | Present in this supplied copy | Realistic boundary |
|---|---|---|
| P&L review | Deterministic figures, comparisons, findings and row/cell sources | Does not prove ledger completeness or business causes. |
| Balance sheet review | Import, reconciliation, known/missing figures, saved report | A balanced equation is not proof of valid accounting classifications or valuation. |
| Sales analysis | Supported sales layouts, totals, customer patterns, pricing and retention views | Needs comparable exports, usable identifiers, quantities and dates; observed behavior is not causal proof. |
| Cash-flow statements | Historical opening/movement/closing checks | Historical statements are not a forward cash-runway forecast. |
| CRM and commissions | Pipeline and target/commission document checks | Does not establish deal outcomes or authoritative compensation policy. |
| CSV/TSV/XLSX and selected text PDFs | Guided import and format-specific restrictions | Not every export works; no general OCR/scanned-PDF capability. Vendor-style fixtures do not certify vendor compatibility. |
| AI second review | Metered review of bounded, masked facts/source samples | Not exhaustive or fully independent; shares upstream assumptions and can produce unusable concerns. |
| Report chat | P&L-based explanation with optional linked sales aggregates | Not an assistant with universal access to all documents, the web or missing facts. |
| Sol helper | Fixed guide search plus optional guide-based AI | Product guidance rather than personalized financial diagnosis. |
| Forecast and marketing ROI | Unavailable/incomplete areas explicitly represented | Do not advertise as existing actionable forecasting or attribution. |
| Prospecting/public research | Legacy modules, source/quote checks | Normal launch pauses discovery; public websites cannot establish private financial causes. |

Detailed source evidence is in entries 02 and 04. “Present” here means code inspected, not every feature independently exercised against a real provider or deployed service.

## What most needs attention

1. **Rejected concerns must not become an all-clear.** An offline fake model returned a concern with an invalid reference. Validation removed it and `review()` returned `done` with no concerns. The existing audit additionally demonstrated the no-concerns label and no save blocker. An unusable review must remain distinct from genuine agreement (`review/ai_review.py:127`).
2. **Citations do not verify meaning.** Number membership permits correct numbers to be attributed to the wrong metric or period. The prior auditor reproduced “Revenue was $100” supported by a net-profit reference. Guard claims with metric/period relations, and test wrong attribution and unsupported qualitative summaries (`insights/interpret.py:244–259`).
3. **Reconcile privacy and consent.** Privacy says no balance-sheet AI despite the second-review workflow, and promises no text cells/email despite PDF text and typed questions being sent. Suggested chat follow-ups omit sales-choice fields while the route defaults to including linked sales. Preserve the user's choice and describe what actually leaves the app (`privacy.html:26,38,42,45`; `_chat_panel.html:47–50`; `financials.py:1137`).
4. **Preserve review provenance.** P&L and sales saving omit review status retained by other report types. A later reader should know which checks ran, coverage, failures, overrides and when, rather than infer them from a generic saved report (`financials.py:786` onward).
5. **Correct price wording and assumptions.** Six observations with five 4% rises increase price 21.665%, yet the no-change rule calls the price unchanged because each move is below 5%. Extra revenue is also not automatically extra profit when price-linked costs change (`insights/pricing.py:248,320–322`).
6. **Align retention and memory controls with reality.** Expired uploads remain in memory until a method sweeps them. Workbook attachment bypasses the aggregate byte-cap check. Offline probes reproduced both (`held_uploads.py:97–115,138–152`).
7. **Make the public product coherent.** The landing invites private uploads; the owner page says uploads are not built and private data is never requested. Replace absolute accuracy language with what is calculated, inferred, confirmed and unknown. Confirm these changes on the deployed build rather than assuming source equals production.

These are audit recommendations; application fixes were not part of this request and were not applied.

## Business realism

The likely early buyer is an owner or bookkeeper who repeatedly reviews exported statements and wants a clear explanation without rebuilding their accounting workflow. The broad original list of consultants, brokers, real-estate agents, freelancers and financial advisors is not a coherent first customer segment. Some need prospect discovery; others need bookkeeping review. A shared label of “small business” does not make those jobs the same.

QuickBooks advertises AI insights and anomaly reporting; Fathom offers analysis, management reports and forecasting; LivePlan supports planning and actuals comparison; ChatGPT can analyze files with Python. Upload plus conversation is therefore insufficient differentiation. The defendable hypothesis is less preparation, clearer corrections and more inspectable evidence on difficult exports. [QuickBooks](https://quickbooks.intuit.com/business-intelligence/ai-report-insights/), [Fathom](https://www.fathomhq.com/), [LivePlan](https://www.liveplan.com/features/easy-financials), [ChatGPT data analysis](https://help.openai.com/en/articles/8437071-data-analysis-with-chatgpt).

Fathom's Excel import guide requires adapting data to its template. That suggests a useful benchmark: can an owner reach a correct, understandable result faster with Solwise on the same export? It does not prove Solwise wins. [Fathom Excel imports](https://support.fathomhq.com/en/articles/1387149-import-financials-from-excel).

The moat would need to emerge from reliable import handling, measured accuracy on unseen permissioned exports, correction usability, recurring review habits and advisor trust. File support, many tests and an attractive mascot do not establish a moat. Model spend is only one cost; support time, onboarding, secure operation and customer acquisition may dominate.

## A concrete next decision

Address the trust/consent defects first. Then run a deliberately small validation round with one chosen segment and genuine permissioned exports. Proposed thresholds, not industry standards: ten participants, at least eight reaching a correct first report without founder file editing, median useful-result time under fifteen minutes, zero silent material misstatements on independently checked results, and documented repeat use on the next reporting period. Show refusals and support time alongside successes.

Test payment behavior with a real, clearly stated offer after usefulness is observed; interviews alone do not prove demand. Compare against their current bookkeeper/accounting workflow and a general AI baseline. If users cannot supply files, resolve clarification questions, or identify an action they value, improve the workflow before adding more agents or document types. Do not extrapolate a revenue forecast or TAM from a handful of users.

## Verification limits

Four offline probes were run successfully in this session. An existing auditor reported a full suite with 3,994 passing, three WebP MIME failures and one skip, plus ten Node passes; its runtime was Python 3.12.14, below this project's declared 3.13+, with a different pypdf version in the full run. That result is attributed and qualified, not presented as our fresh full-suite pass. Our attempted focused pytest run could not start because an existing dependency directory did not provide a runnable pytest package. No dependencies were installed.

The web reader could not access solwise.org; that is a tool limitation, not evidence the service is down. No authenticated live workflow, visual browser pass, real AI accuracy benchmark or uptime assessment was performed. This copy has no Git history, so recent milestones were established from current code and attributed development notes rather than an independently verified commit diff.

Signed: Codex — GPT-6.
