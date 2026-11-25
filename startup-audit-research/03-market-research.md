# Solwise: market, substitutes, and a credible path to usefulness

Entry date: October 13, 2026, America/Los_Angeles. Author: Codex Market Researcher, GPT-6.

## Conclusion

Solwise has a credible product opportunity as a **plain-language review of financial exports with inspectable calculations and explicit uncertainty**. The market does not need another general promise to “chat with your numbers.” Accounting platforms, financial reporting tools, and general AI already sell substantial parts of that experience. The strongest possible reason to choose Solwise is that it makes messy input, missing data, reconciliation differences, and evidence easy for an ordinary owner to understand and resolve.

That is a hypothesis, not validated positioning. No customer interviews, purchase behavior, retention cohort, customer acquisition cost, or independently measured productivity improvement was supplied for this research. The evidence supports a useful problem and strong competition; it does not establish product-market fit or a viable business.

Recommended first wedge: a recurring monthly review for a small owner-managed service or retail business that already gets exports from a bookkeeper, wants to understand them, and does not want to replace its accounting system. A bookkeeper who uses Solwise to explain those exports to clients is a second buyer hypothesis worth testing separately. Do not blend both into one launch message before determining who actually uses and pays for the product.

## What this research did and did not establish

I read the local `Solwise-V1-main/docs/brain/03 Status.md`, `HANDOFF.md`, and public `landing.html` and `for_owners.html` templates. These are product evidence and development records, not proof that every described feature is deployed or that every verification claim is independently reproduced. Status entries are newer than substantial parts of the handoff. This entry does not rerun application tests or assess legal compliance.

External research used official vendor documentation, first-party pricing pages, the Federal Reserve Small Business Credit Survey, UK government statistics, and SBA resources. Public pages were retrieved during this session. Search crawl dates and vendor “updated” labels vary; they do not guarantee every feature is available to every customer on this date. Marketing descriptions show advertised capabilities, not independent accuracy measurements. Prices are snapshots, can vary by geography, currency, eligibility, tax, billing term, and promotion, and should be checked again before making a buying decision. No account was created and no paid provider call was made.

## Product understanding and realistic capabilities

The latest local status describes CSV/TSV/XLSX imports, text PDF extraction for selected statements, deterministic financial checks, an optional AI second check, saved reports, sales/customer analysis, balance sheets, cash-flow statements, CRM pipeline/commission documents, one-report grounded chat, and a guide-based helper. It also records important limits: some AI features were verified with fake models; PDF real-provider testing was still outstanding; scans and selected formats are refused; large sales files send only a sample to the AI; saved check provenance differs across report types. These are development-record claims, not a broad certification of financial accuracy.

The distinction between capabilities matters commercially:

| User question | Realistic contribution from the present design | Additional evidence needed for a stronger answer |
|---|---|---|
| “What changed in my profit?” | Calculate and explain supported differences between supplied periods; cite the source rows. | Comparable periods and categories, explicit units, resolved blanks, and correctly read statements. |
| “Why did sales fall?” | Identify observable changes and possible explanations labelled as unproven. | Product/customer detail, pricing, volumes, channels, timing, and often direct investigation. |
| “Am I running out of cash?” | Describe historical cash movements or liquidity visible in uploaded files. | Current bank balance, receivables/payables timing, commitments, financing, and an explicit forecast model. |
| “Should I raise prices?” | Show price history, discounts, and arithmetic scenarios supported by sales data. | Demand response, competitive context, capacity, margins, and a prospective experiment. Historical association does not prove elasticity. |
| “Which customers should I contact?” | Prioritize patterns visible in customer-level sales records. | Stable customer identifiers and a check that missing exports, seasonality, and channel migration did not create false churn. |
| “Is this commission correct?” | Recalculate a documented formula and flag disagreement with the sheet. | The actual approved compensation policy, exceptions, and manager review. A mismatched sheet is not proof of misconduct. |

The useful product is a **review and investigation aid**. It can reduce arithmetic and explanation effort. A report cannot certify that the underlying books are complete, establish causation, provide an audit opinion, or promise the financial result of an action. It should be valuable even when the optional AI is unavailable: the upload review, calculations, missing-data notices, and next evidence to collect must stand on their own.

## Evidence that the problem exists

The Federal Reserve's March 3, 2026 employer-firm report found rising costs and sales acquisition to be prominent challenges. Its underlying 2025 survey received 6,525 responses from firms with 1–499 employees and was a nationwide convenience sample, not a random sample. It also reports that accuracy and adapting AI tools to business needs are leading challenges among AI users. These findings make financial clarity and trustworthy explanations relevant; they do not establish demand for Solwise, apply automatically to nonemployers, or show that a report changes business outcomes. [Federal Reserve report and methodology summary](https://www.fedsmallbusiness.org/2026-report-on-employer-firms)

The detailed report lists increased costs at 73%, paying operating expenses at 54%, uneven cash flow at 50%, and weak sales at 48% among employer respondents. These categories support testing a concrete cash/profit review workflow rather than marketing abstract “business intelligence.” The questionnaire changed for some financial challenges, so historical comparisons need care. [Federal Reserve full report](https://www.fedsmallbusiness.org/-/media/project/clevelandfedtenant/fsbsite/reports/2026/2026-report-on-employer-firms/2026-report-on-employer-firms.pdf)

Geography must be selected explicitly. The repository includes UK-oriented fixtures and dollar examples, but those do not settle the commercial market. The UK government's 2025 release estimates 5.7 million private-sector businesses, with 75% having no employees apart from owners. This is a dated population baseline, not a Solwise addressable market; I have not established that it is the latest release as of this entry. Definitions also differ from the US employer survey. [UK 2025 business population release](https://www.gov.uk/government/statistics/business-population-estimates-2025/business-population-estimates-for-the-uk-and-regions-2025-statistical-release)

Do not multiply all small businesses by an assumed subscription fee and call the result TAM. The needed filters are: selected country, actual export availability, repeated review need, dissatisfaction with existing tools, permission to upload data, ability to resolve importer questions, reachable acquisition channel, and demonstrated willingness to pay. Every filter is currently unknown.

## Competitive and substitute landscape

| Option | Verified advertised workflow | Implication for Solwise |
|---|---|---|
| QuickBooks Online | Accounting plus reporting; Intuit advertises AI insights/anomalies in Plus and Advanced. | A business already paying for QuickBooks can compare Solwise against features inside its existing workflow, not only against a separate subscription. |
| Fathom | Financial analysis, management reporting, budgets/scenarios, three-way forecasting, consolidation, KPIs, and AI commentary. | Competing on broad financial reporting scope is difficult. Solwise needs a narrower advantage in review clarity or onboarding effort. |
| LivePlan | Business planning, financial forecasts, accounting connections, and actual-versus-plan review. | Forward-looking planning is already a distinct established workflow; historical report explanation alone is not a replacement. |
| ChatGPT data analysis | Uploaded-file questions, Python calculations, tables, and charts. | The upload-and-chat experience is an available substitute. Solwise must prove a more repeatable and easier-to-check financial workflow. |
| Document intelligence platforms | Structured document extraction with confidence signals and review patterns. | Extraction and citations alone are not a durable moat; product value must include domain checks and owner-friendly exception resolution. |
| Spreadsheet plus bookkeeper/accountant | Existing human review and calculation workflow; strength varies by business. | Often the real incumbent is a trusted person and an existing spreadsheet. Solwise can complement that relationship if it saves review effort. |
| Free or low-cost business counseling | SBA resource partners offer counseling and training. | Advice is not always a premium subscription category, and human help can compete on trust. |

QuickBooks' official insights page advertises historical trends, anomaly reports, graphs and further analysis for Plus and Advanced. Its pricing page separately lists beta AI chat in Simple Start and scenario/budget chat in Plus. Availability and maturity differ by feature. I did not test these claims. [QuickBooks insights](https://quickbooks.intuit.com/business-intelligence/ai-report-insights/), [QuickBooks US pricing/features](https://quickbooks.intuit.com/pricing/)

Fathom already supports accounting connections and Excel/nonfinancial data imports. Its Excel guide describes adjusting exported P&L and balance-sheet data to a Fathom import template and re-uploading updates. This suggests a testable opening for Solwise: reducing template preparation and making import questions intelligible. It does not show that Solwise currently succeeds on more real vendor exports. [Fathom integrations](https://www.fathomhq.com/integrations), [Fathom Excel import guide](https://support.fathomhq.com/en/articles/1387149-import-financials-from-excel)

LivePlan advertises linked financial forecasts and accounting imports; the price page distinguishes Standard and Premium. Its extracted comparison table loses some visual checkmarks, so feature placement should be checked in the rendered site before asserting exact plan entitlements. [LivePlan financial forecasting](https://www.liveplan.com/features/easy-financials), [LivePlan pricing](https://www.liveplan.com/pricing)

OpenAI's data-analysis guide supports spreadsheets, PDFs, Python-backed calculations, row review, and charts. It advises reviewing code and assumptions, and cautions that complex layouts or image-based tables may not yield exact values. Solwise therefore cannot claim general AI only guesses or cannot calculate. A credible differentiator is a fixed, inspectable financial methodology, consistently disclosed missingness, and a smoother route through corrections. [ChatGPT data analysis](https://help.openai.com/en/articles/8437071-data-analysis-with-chatgpt)

Microsoft's official document guidance discusses extraction confidence and human review. Confidence-based review is an established engineering pattern; a second AI check is not automatically an independent audit. Shared parsing assumptions or incomplete source context can leave both checks wrong. Solwise should measure the combined workflow on unseen documents and explicitly distinguish calculation checks from source completeness. [Microsoft accuracy and confidence guidance](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/concept-accuracy-confidence)

SBA's resource network offers free or low-cost counseling and training through organizations including SBDCs and SCORE. A referral or education channel may be plausible, but this research establishes no partnership, endorsement, or distribution access. [SBA local assistance](https://www.sba.gov/counseling/local-assistance/)

## Price reference points and commercial caution

The US QuickBooks page retrieved in this session shows regular monthly figures of $38 for Simple Start, $85 for Essentials, $140 for Plus, and $340 for Advanced, alongside a 50% introductory offer for three months. These are accounting bundles, so their prices cannot be treated as willingness to pay for Solwise's analysis layer. [QuickBooks pricing](https://quickbooks.intuit.com/pricing/)

LivePlan shows Standard at $20 monthly or $15 per month paid annually, and Premium at $40 monthly or $30 per month paid annually. Those prices cover a broader planning product. Fathom's dynamic pricing page yielded different selected company tiers between search extraction and a direct page fetch; I do not rely on the single-company figure. The direct fetch displayed Pro at $450 per month for 25 companies and Portfolio at $67 per month for 100 companies, with tax excluded. Currency/selection should be reconfirmed in the rendered calculator. Portfolio and Pro are different packages and should not be compared as interchangeable seats. [LivePlan pricing](https://www.liveplan.com/pricing/), [Fathom pricing](https://www.fathomhq.com/pricing)

Practical inference: there is an established paid category, but a standalone explanation tool must demonstrate incremental value. An owner's existing accounting subscription is a sunk workflow commitment; lower price alone does not remove switching, upload, and trust friction. No Solwise price is recommended as validated. A per-review offer may fit occasional users better than a subscription; recurring monthly review may support a subscription only after repeat use is observed.

AI token spend is only one cost. Measure file troubleshooting, human support minutes, authentication support, storage/backup/hosting, payment costs, refunds, and acquisition. A cheap model call cannot rescue a workflow requiring an hour of founder assistance per customer. Actual unit economics require measured costs and paying usage; none were supplied here.

## Differentiation that can earn trust

The promising differentiators are an explicit distinction between blank and zero; showing owner-readable cell/row sources; recalculating printed totals; letting the user resolve ambiguous categories and dates; labeling unproven causes; and preserving usefulness when AI is unavailable. These mechanisms are more specific than a general “accurate AI” promise.

They are not yet a moat. A stronger advantage could accumulate from a permissioned corpus of difficult exports, measured failure patterns, consistent import correction, and a reputation with advisors. That requires rights to data, reliable operations, and deliberate benchmarking; synthetic fixtures alone do not demonstrate broad vendor compatibility. Do not present a large automated test count as a measure of market demand or real-world extraction accuracy.

The current public templates create a commercial trust problem. The landing page invites private P&L uploads, while `for_owners.html` says document upload and private data are not built and today only public information is read. The latest status describes substantial private uploads. This contradiction is visible in local source, not verified live. Reconcile positioning around the supported workflow and maintain a capability matrix with built, live, tested with a real provider, and planned tracked separately. Avoid absolute “nothing is guessed” language where parsing heuristics or AI-proposed rows are involved; explain what is inferred, checked, and confirmed.

Public business research is a separate job from private financial review. Combining them may be valuable later, but a website quote cannot establish the cause of a margin decline. Business discovery also introduces an unrelated acquisition audience. Keep the first commercial promise focused until research shows both workflows serve the same repeated buyer need.

## Validation plan before expansion

The following are proposed experiments and decision rules, not observations or industry benchmarks. Obtain appropriate participant consent; use their own permissioned data or synthetic demonstrations. No outreach was sent in this research.

1. **Problem interviews:** recruit six owners and four bookkeepers in one country and one or two business categories. Ask them to show their latest financial review, what triggered it, who helped, and what they did afterward. Avoid asking whether they “like AI.” Proceed only if a repeated review problem appears without prompting; record alternatives they actually used.
2. **Unseen export benchmark:** gather at least 20 consented, anonymized files across the selected accounting systems and real messy layouts, with independent human answer keys. Measure correct periods/units/categories, blank-versus-zero errors, silent errors, justified refusals, and completion time. Any silent material financial error should block that claimed format until repaired and retested.
3. **Workflow comparison:** use the same files and questions in Solwise, the participant's existing process, and an available general AI workflow. Counterbalance order where feasible. Measure time to a correct usable answer, manual corrections, source inspection, user comprehension, and support needed. A prototype that looks clearer but produces no practical advantage is not differentiated.
4. **Owner comprehension:** after the report, ask the participant to explain one finding, its evidence, its uncertainty, and the next check in their own words. Proposed gate: eight of ten can distinguish an observed change from a possible cause without coaching. Revise if the AI's confidence overwhelms uncertainty labels.
5. **Real willingness to pay:** once a reliable pilot exists, offer a clearly scoped paid review or cancellable pilot at two disclosed price points. Treat completed payment and repeat purchase as evidence; survey interest and waitlist emails remain weaker signals. Do not use misleading checkout scarcity or charge for an unavailable service.
6. **Monthly return:** ask owners to return at the next close without concierge reminders beyond agreed research contact. Track a second upload, repeat question, discovered discrepancy, or actual review decision. If value is occasional, test per-report delivery rather than forcing subscription retention.
7. **Advisor channel:** have three bookkeepers use it for one consented client each. Measure preparation time and whether the client better understands the report. Determine who should hold the account and control permissions before promising multi-client collaboration.

For a first round, set a modest operational target such as a correct report within 15 minutes and no more than ten minutes of support per accepted file. These are proposed gates to expose friction, not externally validated thresholds. Report failures and refusals alongside successes so cherry-picked clean exports do not create a false compatibility story.

## Scope decisions and next research questions

Highest-priority unknowns: buyer versus user; first country and vertical; actual recurring review frequency; supported exports from real software; whether users can resolve questions without an accountant; privacy objections; trust in source references; willingness to pay; and whether findings change a useful investigation or action.

After those are answered, research integration demand, referral economics, and a deeper advisor workflow. Defer expansive forecasting, autonomous pricing, tax guidance, loan approval claims, and large competitive-intelligence promises until the necessary models, evidence, and user need exist. A measured narrow win can justify expansion; a broad capability list cannot substitute for it.

The next research entry should record interview evidence and benchmark outcomes with consent scope, sample composition, errors, and what changed in the product hypothesis. Nothing in this entry warrants a claim of traction, a revenue forecast, or a valuation.

Signed: **Codex Market Researcher — GPT-6**
