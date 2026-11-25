# Sol everywhere (always AI) and the combined dashboard: design

Date: 2026-10-13. Status: draft for owner review. Brainstormed with the owner in chat; every decision below is theirs unless marked "my call".

## 1. Goal and test

Goal: a signed-in owner reaches a finding with the least thinking.

- Sol, the helper, is on every page and answers any question about the owner's business and Solwise. For signed-in owners it is always AI: no "Ask the AI" step, no per-question credit prompt.
- One dashboard replaces the six-areas page: tabs, a plain-English "you're looking at" callout on each, Back/Next arrows, little on screen at once.
- Test for every choice: does the owner do less thinking to get to a finding?

Not in scope: payments or plan upgrades, balance-sheet storage (BS-2), renaming Gambit to Solwise in code, deleting the old report-chat code or its saved history.

## 2. Decisions taken (owner)

| # | Decision | Owner's words / choice |
|---|---|---|
| S1 | What Sol may send to the AI | Anything needed to answer; use business search and calculation when necessary; "whatever makes it easier for the client". Read as: calculated figures, findings, periods, what is missing, business name, saved research. **My call: never the uploaded file, row-level data or line ids** (unchanged rule). |
| S2 | Sol's brain | Approach 2: small toolbox, at most 3 model calls per question. Test Groq tool-calling first; fall back to code-built context with one call if it is unreliable. |
| S3 | Limits | A per-user daily question cap for testing; Groq paid plan later. |
| S4 | Signed-out visitors | Free guide search plus a sign-in prompt. No AI call. |
| S5 | New storage (approved) | Two small tables in the existing `chat.db`: Sol consent (per account) and the last 20 Sol messages per owner (owner-only, "Clear conversation", deleted with the account's data). |
| S6 | Report page | Sol takes over on the report page; the old report-chat panel is hidden there. Its code and saved history stay untouched. |
| S7 | Rules | "User-click only" is reworded: sending a question is the click, including any search or calculation Sol runs for it. `privacy.html` updated to say what Groq now receives. |
| D1 | Dashboard | Combine with the six areas; tabs with arrows explaining what you are looking at; attractive and not crowded. Owner then delegated the rest: "go off your own intuition, whatever will be most lucrative". |

## 3. Sol

### 3.1 Placement
One include of `_sol_widget.html` in `base.html` and `_public_base.html`; remove the per-page includes in `areas.html` (now the dashboard) and `help.html`. The widget gets `data-page` (the endpoint name) and optional `data-report`, `data-business`, `data-tab`. These are hints only: the server re-checks ownership of every id and a foreign or missing id is the same 404 as elsewhere.

### 3.2 Routes
- `POST /sol/ask` (new, replaces `/help/ask`): private endpoint (add to `PRIVATE_ENDPOINTS` and `_RETURN_AFTER_LOGIN`), CSRF and same origin, `no-store`. Body: `question`, page hints. Returns JSON `{state, text, figures, next_step, links}`.
- `POST /sol/consent`, `POST /sol/clear`: same protections.
- `GET /help/search` stays public (free guide, signed-out Sol and product-question chips).
- `/help/ask` is removed; its route and tests are deleted, not left dead.

### 3.3 How a question is answered (signed in)
1. Rate/cap check (3.6). If consent is not recorded, the panel shows the one-time notice first and the question waits.
2. Code builds the first prompt: Sol's rules, the guide entries that match, the owner's headline findings and metric ids for the chosen reports (same selection logic as `insights/chat.py`), the page hints, and the last few exchanges.
3. Model call 1. It may answer, or request tools. Tools (all read-only, all owner-scoped):
   - `get_figures(topic, period)`: verified metrics and findings from the owner's saved reports.
   - `calculate(op, args)`: engine operations only (change, percent change, ratio, share, average) over figures already fetched; never model arithmetic.
   - `search_businesses(type, place)`: existing OpenStreetMap discovery; at most 1 per question; rate-limited like `/discover`.
   - `find_help(query)`: guide search.
4. Up to 2 more model calls to use tool results. Hard stop at 3 calls, no retry, no fallback model.
5. Validation (reuse `chat.validate_answer` ideas): every number must appear in the context or a tool result; cited figures must match the engine; causal wording is downgraded to "possible reason, not proven"; links and addresses are dropped unless they came from a tool result or an internal route. An answer that fails validation is replaced by the fixed safe reply, never shown.
6. Result is stored in the owner's Sol history (S5). Identical repeat question with the same figures returns the saved answer with no model call.

The original bug ("What does my data mean?" gives "not sure") is covered by step 2: the headline findings are already in the prompt, so Sol summarises them.

### 3.4 Answer style
Two to four short plain sentences, then a collapsible "Figures used" (formula, period, source), "Possible reason, not proven" when relevant, one next step, and links to the right dashboard tab. No tax, legal or investment advice. Scope: the owner's business, their files, Solwise, and general business knowledge labelled "General, not from your files". Unrelated requests get a short polite redirect.

### 3.5 Chips
Per page, pre-written. Product questions ("What is net revenue?") are answered instantly and free from the guide. Data questions ("What should I fix first?", "Why did revenue fall?") go through 3.3. Signed-out visitors see product chips only.

### 3.6 Budget and limits
- Ledger `purpose` `sol_question` on the first call and `sol_step` on follow-ups; every call is reserved before and settled after (worst case reserved, one request, no retry). Sol reserves with 0 credits so it does not drain the shared 20-credit pool (verify the ledger accepts 0 credits in the plan; if not, add a Sol-only path without a schema change).
- Per-user daily question cap, in memory like `web/chat_limits.py` (restart clears it): env `GAMBIT_SOL_USER_DAILY_QUESTIONS`, default 30, plus one question at a time per user. The existing per-user and app-wide dollar ceilings still apply. Invalid env value stops startup, like the existing AI settings.
- Groq HTTP 429: "busy, try again in a minute", nothing charged, the typed question is kept.
- AI unreachable or off: Sol shows the best guide matches and says the AI is unavailable. Never a dead end.
- Logs hold ids, token counts, amounts; never the question or the answer.

### 3.7 Storage (chat.db, additive migration)
`sol_consent(owner_id PRIMARY KEY, accepted_at, version)` and `sol_messages(id, owner_id, role, text, created_at)` (last 20 per owner kept). Forward-only, one transaction, version bump inside it, refuse any unexpected shape, synthetic-data tests only (same rules as books.db). Deleted with the account's data and by "Clear conversation".

### 3.8 Security and privacy
- Owner scope on every tool; another owner's id is a 404.
- Tool results, search results and page text are untrusted data; injection tests required.
- Never send the file, row numbers, line ids, hashes or raw identifiers. Business name and saved research are sent only after the consent notice.
- `privacy.html` gains: what Groq receives, retention of Sol history, how to clear it.
- Architecture rule updated in `docs/brain/01` and decision recorded in `02` (dated, with why).

## 4. Dashboard

Replaces `/areas`; `/areas` redirects to it (also sidebar link and the "Your six areas" labels become "Dashboard").

### 4.1 Layout
Seven tabs: Overview, Revenue, Marketing, Customers, Efficiency, Busy times, Pricing. Tab strip scrolls sideways at phone width. Tabs are real links (`?tab=revenue`), work without JavaScript, are keyboard operable (arrow keys, roving tabindex), and keep the chosen reports in the URL.

Every tab starts with a blue "You're looking at…" callout (plain words, says where to look first, with a pointer arrow at the content). Every tab ends with Back and Next arrows; Next names its destination ("Next: Revenue"). Overview, then Next, Next… is the lowest-effort path.

### 4.2 Content per tab
- Overview: three tiles (net revenue with change, net profit with margin, what is waiting for a file), then the single most valuable finding, then "What to upload next".
- Area tabs: one chart or a few figures, the area's finding (finding, impact, next action, limits), "How calculated" folded. A missing file shows an invitation naming the exact file and what it would reveal, not an empty chart.
- Revenue tab also holds the CRM and pipeline cards; Pricing and Customers tabs link to the full pricing and retention analysis pages.
- Report pickers collapse into one "Using: profit and loss, sales file" line that expands.

### 4.3 Most-valuable-first (my call, on the owner's "most lucrative")
- Findings are ranked by measured dollar impact (for example "revenue fell $2,515"), largest first. Only amounts the engine calculated are used; nothing is estimated or projected, so "evidence or nothing" holds. A finding with no measured amount ranks after those that have one.
- "Unlock" cards on locked areas say, in dollars where known, what the missing file would let Solwise show. No fabricated size of prize.
- Sol is told the current tab and reports, so "why did this fall?" is about what the owner is looking at.
- No payment or upgrade UI (not authorized).

### 4.4 Charts
Inline SVG built server-side, no new dependency, readable in light and dark, with a text alternative and the underlying figures available as a table. Simple line (monthly series) and bar (comparisons) only.

### 4.5 Unchanged
Engine, stores and figures (`books`, `books_store`, `insights/areas.py` view model). The dashboard is a new presentation of the same verified data. Private-by-default rules, owner scoping and `no-store` headers carry over.

## 5. Build order (each step has its own tests)
1. Groq tool-calling probe: extend `GroqClient` additively (tools, tool-call messages), scripted fake first, then at most 3 real calls with the owner's explicit yes. Decide go or fall back to one call with code-built context.
2. Sol core: tools, prompt builder, validator, budget, history/consent storage, routes. Fake model only.
3. Sol widget: everywhere, chips, consent notice, clear, error states.
4. Dashboard: view model reshaping, tabs, callouts, arrows, SVG charts, `/areas` redirect.
5. Rules, privacy page, brain notes, handoff.
6. Verification: full pytest and Node, mutation checks on the validator, cap and ownership, browser pass at 1280 and 375 in light and dark, keyboard pass.

## 6. Risks and open items
- Groq free plan is about 1 request a minute and a question can use 3 calls: a single chat can feel slow or hit 429 until the paid plan. Accepted for testing (S3).
- gpt-oss-20b tool-calling reliability is unproven: gate in step 1.
- The in-memory cap resets on restart and is per process: fine for testing, not for launch.
- The report-chat panel and `chat.db` history stay as dead-ish weight until the owner decides to remove them.
- Real Groq calls and a solwise.org restart both need the owner's explicit yes.
