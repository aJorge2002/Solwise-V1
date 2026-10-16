# Conversation and agent collaboration audit

## Entry 1 — Scope and verdict

Audit date: 13 October 2026 (America/Los_Angeles). This is a source inspection of the supplied Solwise application, code name Gambit. No application code was changed, no real customer records were opened, no live model or network requests were made, and no runtime test results are claimed here. The illustrative exchanges below are synthetic design examples, not transcripts of Sol or other development bots.

The strongest conversational product is a small, useful interpreter of calculations already produced by the app. It can explain a saved P&L, identify available cost and margin movements, disclose missing values, and suggest the next relevant question or file. It is not yet a general financial adviser, an autonomous investigator, or one assistant spanning every document type. A friendly mascot should not obscure those limits.

Judgment scores for conversation alone: **scope honesty 8/10; numerical safeguards 8/10; semantic verification 4/10; conversational continuity 5/10; discoverability and helpful recovery 6/10; proven live reliability unknown.** These are qualitative audit judgments, not benchmark measurements. The combined conversational readiness judgment is **6/10**, with numerical checks and clear uncertainty providing the main strength and incomplete meaning checks providing the main risk.

The development notes report fake-model verification for D4 and report that the new help bot has not been verified against real Groq or in a real browser. Those are prior-agent statements, not independently reproduced results. See [HANDOFF.md](../Solwise-V1-main/HANDOFF.md#d4-report-chat-where-kiro-stopped) and [Status](../Solwise-V1-main/docs/brain/03%20Status.md#help--faq--sol-the-helper-2026-10-13-claude-owner-asked-for-it).

Signed: Codex Conversation Auditor — GPT-6.

## Entry 2 — What is actually implemented

| Surface | Implemented behavior | Practical limitation |
|---|---|---|
| Report chat | One saved P&L, optional linked sales totals, deterministic selection of figures, fixed system prompt, strict output schema, cited answer sentences, code-built Figures used table | Does not acquire outside evidence or independently compute missing totals; not a universal document chatbot |
| Report continuity | Last three exchanges can enter a request; terse follow-ups can inherit earlier metric context | History is optional under the token ceiling and earlier answers are truncated to 400 characters |
| Report storage | Last 20 message rows per report, scoped by owner and report, clear/delete flow | This means approximately ten question-and-answer exchanges, not twenty complete exchanges |
| Free Sol helper | Searches fixed FAQ/glossary; displays a matched answer and related topic buttons | Matching is search over a curated guide, not understanding of the owner's business |
| Optional Sol AI | Explicit button, one metered Groq request, guide and typed question only | No prior chat history is sent; its response validation checks numeric tokens, not feature claims |
| Research evidence | Exact quotation checks plus conservative lexical claim checks | Quote authenticity does not prove source truth or full semantic support |

Evidence: `insights/chat.py:47–60, 85–113, 560–569, 753–791, 848–914`; `insights/chat_store.py:4,26`; `_chat_panel.html:30–54,72–94`; `insights/help_bot.py:28–34,51–66,73–110`; `web/static/sol.js:87–99`; `research/deep_research/claim_checks.py:1–23`. All code paths here and below are relative to `Solwise-V1-main/src/gambit/`.

There is useful genuine engineering behind this: free guide lookup precedes optional AI, calculations stay useful when the model is unavailable, the report panel works as a plain form, and reasons carry a visible uncertainty tag. Source inspection supports these implementation facts. It does not establish how accurately real provider outputs answer diverse user questions.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 3 — Meaning is not the same as number matching

The report validator checks that citations exist, sentence length fits, numeric tokens are allowed by the cited references, links are absent, and some instruction leakage is blocked. It then labels a sentence as a possible reason if its model-supplied kind is `reason` or a causal keyword is present. The shared `_grounded` function does **not** verify that the right value is attached to the right metric, period, subject or direction. It also allows small plain integers from 0 through 12 and reporting years as contextual numbers. Evidence: `insights/chat.py:878–903`; `insights/interpret.py:244–259`; causal vocabulary in `insights/interpret.py:97`.

Consequently, a sentence can contain a legitimate cited number while assigning it to the wrong month, calling revenue profit, reversing an increase into a decrease, or asserting an unsupported operational fact without any new number. This is a code-inspection risk; no real bot failure is claimed. The UI's statement that Solwise checks every figure is materially narrower than a guarantee that every answer is correct (`_chat_panel.html:13`). Keep that distinction visible in marketing and product copy.

The helper has a weaker check. Its allowed number set is built from the entire outgoing prompt, including the owner's question (`help_bot.py:78,109`). A hypothetical question containing “unlimited exports for 42 credits” could make `42` an allowed output token; the check would not establish that exports or that price exist. An invented feature expressed without digits also passes the numeric check. The system asks the model to avoid invented facts, but instruction alone is not validation (`help_bot.py:28–34,58–66`).

Desired behavior: helper answers should identify the guide entries used; product features and costs should come from versioned facts; report narrative should bind metric, value, period and comparison direction together. For high-confidence financial prose, generate straightforward facts from structured calculation records and reserve model wording for clearly labeled interpretation. This is a recommendation, not a change made during this audit.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 4 — Quote checks: valuable, bounded evidence

The research layer verifies that a quote appears in the fetched source and checks obvious added scope, numbers, negation, dropped qualifiers, temporal claims and some role reversal. It records more expansive interpretations separately. The module explicitly acknowledges that these are lexical rules, not semantic entailment verification (`research/deep_research/claim_checks.py:1–23`; `research/deep_research/analysis.py:184–190,250–261`).

A quote proves that the retrieved text contains those words. It does not prove the business delivers what it advertises, that the text is current, that a third party independently confirmed it, that omitted surrounding text leaves the meaning unchanged, or that it caused a financial change. The planned T12 task describes broader AI assessment of reliable evidence, but that specification should not be presented as a completed general-purpose verifier. See [T12 planned task](../Solwise-V1-main/src/agents/docs/task-specs/check-support-for-key-claims.md).

Recommended conversational wording: “The company's website says…” for self-description, “This passage supports…” for narrow textual support, and “This remains a possible explanation…” for a hypothesis. Avoid “verified business fact” when the system has only confirmed a quotation.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 5 — Continuity and recovery

Report chat already has a reasonable bounded conversation design: one question, up to four short answer sentences, up to two uncertainty statements, one next step, report-specific starters and saved repeats. Its history lasts across page loads but only three exchanges can reach the model. Sol's help widget is visually a conversation while each AI request is a standalone question (`chat.py:47–60,109–111,560–569`; `help_bot.py:78`; `sol.js:63–100`). A user asking “What about that?” in the helper should not be encouraged to assume remembered context.

The report cache key contains the cleaned question, prompt version, model and selected context IDs; it does not include prior conversation text or a digest of the selected figure values (`chat.py:794–798`). Owner/report lookup limits cross-report reuse. Within a report, an identical ambiguous follow-up with the same IDs could reuse wording from a different conversational context. A corrected or newly linked sales context also deserves value-sensitive cache invalidation. Verify these cases before advertising conversational memory or repeats as universally equivalent.

Recovery should explain the exact state and offer one action: missing data, unsupported answer, server unavailable, exhausted allowance and insufficient evidence are different states. The report implementation distinguishes many of these (`chat.py:62–83`). The help bot collapses different budget scopes to “today's AI allowance” and describes a validation failure as an availability problem (`help_bot.py:36–42,85–87`). That can mislead a user whose total credit allowance is exhausted.

Recommended response rhythm: answer the direct question; name the evidence; state one important limit; offer one useful next step. Ask one clarifying question when multiple periods or businesses fit. Preserve the user's wording and resolved context instead of asking them to repeat known information. Never imply a new upload will prove causation merely because it contains more rows.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 6 — Privacy language and control clarity

The report consent says that no customer name or email is sent (`_chat_panel.html:73–74`). The implementation avoids sending the original file and many structured fields, but it sends the owner's cleaned free-text question and recent question history (`chat.py:88–97,194–196,560–569`). A user can type identifying details into those strings. The helper likewise sends the typed question (`help_bot.py:78`). Therefore absolute “never your email” language is stronger than the implementation can guarantee.

Recommended copy: “We send the calculated figures selected for your question, your question, and recent conversation context to Groq. We do not send the original uploaded file. Avoid including names, emails or other sensitive details in your question.” If stronger protection is desired, explicitly define and test redaction before making stronger claims. Also clarify that retained history is 20 individual messages, around ten exchanges.

The follow-up question is a submit button with no local credit reminder (`_chat_panel.html:45–51`). The initial consent block contains the per-question credit wording, but disappears after consent (`_chat_panel.html:72–75`). A small persistent “New questions use one credit; saved identical answers are reused” cue would make continuation costs clearer. This is a reversible UX recommendation, not a billing change.

The follow-up form also omits the main form's `sales_offered` and `use_sales` inputs (`_chat_panel.html:47–50,68–70`). The route defaults to including linked sales when `sales_offered` is absent (`web/financials.py:1135–1140`). Thus a user who deselects sales for an initial question can have sales included again by clicking a suggested follow-up. This is a concrete source-level behavior requiring a regression scenario; no runtime reproduction was performed.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 7 — Mannerisms suitable for Sol

Use calm, friendly language anchored to the task. Prefer “Here's what the report shows” over compliments or claims of expertise. Be cheerful around orientation and progress; be measured around losses, missing data and errors. Avoid “Oops, I lost my train of thought” when the actual event is a failed guide request (`sol.js:99`); it hides a technical state under a personality flourish.

Suggested behavioral contract:

1. Give the most useful supported answer first, usually in two or three sentences.
2. Distinguish a calculated result, user-supplied statement, public-source claim and hypothesis in the wording.
3. When uncertain, name what is missing and what it prevents you from concluding.
4. Offer one relevant next step and disclose when it sends data or uses a credit.
5. Use one focused clarification at a time. Do not ask for facts already available in the active report.
6. Explain limitations without defensive disclaimers or repeated apologies.
7. Admit an unsupported answer was withheld; do not imply the user's data was wrong.
8. Do not promise to search, remember, contact someone, update records or act in the background without a real tool and authorization.
9. Show current scope in the interface: “Help with Solwise” versus “This P&L report.” Explain any handoff before moving to another context.

The requested audit identity signature belongs at the end of each research entry. It should not be silently adopted as Sol's customer-facing identity. The current application model ID is `openai/gpt-oss-20b` via Groq (`research/groq.py:32`); it must not identify itself as this auditor's GPT-6.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 8 — Smooth agent handoff protocol

This protocol is proposed for future product agents and for development coordination. It is not proof of a deployed agent network. Existing `src/agents/docs/task-specs/` describes intended roles, and T20 retains human approval before export or outreach; those planning documents are distinct from current runtime capabilities. [T20 planned task](../Solwise-V1-main/src/agents/docs/task-specs/review-and-approve-result.md) says outreach messages are not automatically sent.

Every handoff should carry a compact structured packet: user goal; permission and spend boundary; owner/report context identifiers; source and calculation references; established facts; hypotheses; missing information; requested output; latest user correction; and a stop condition. Send the least data needed and keep raw personal data outside the packet unless specifically necessary and authorized. A useful format is:

```text
Goal: Explain a selected margin movement.
Context: Synthetic report R1, August versus July, GBP.
Facts: Cite metric IDs and display values from the deterministic engine.
Uncertainty: No product-level costs or transaction mix supplied.
Request: Explain the arithmetic relationship and list one investigation.
Permissions: Read only; no external calls, customer contact or spending.
Return: Answer, references, remaining uncertainty, check performed.
Stop: No next action unless authorized; do not label a cause proven.
```

The receiving agent acknowledges the goal and missing input once, performs its bounded task, and returns evidence rather than a confidence flourish. The coordinator checks citations against the originating records, carries unresolved uncertainty forward, and produces one coherent user answer. Agents should challenge contradictions directly and politely, without replaying the entire chain of thought or transferring unnecessary chat history.

Do not let an agent's “I verified it” become evidence by repetition. Require a check name, result, environment and limitation. If tools fail, distinguish completed work from unfinished work. Planned retries in older task specifications must not override the live app's metered single-request/no-retry policy (`chat.py:14–15`; `help_bot.py:1–2`).

Signed: Codex Conversation Auditor — GPT-6.

## Entry 9 — Synthetic flow examples

These examples are invented to illustrate desired behavior. No numerical values or customer statements below are observations from live data, and no example represents an actual Sol or agent transcript.

**Missing value.** User: “Why is my margin missing?” Sol: “This report has a blank revenue value for that month, so Solwise cannot calculate its margin. It keeps the value unknown rather than treating it as zero. Fill in that value and upload the corrected statement.” Use this wording only when the engine confirms that exact missing dependency.

**Causal question.** User: “Did marketing cause the sales drop?” Sol: “The statement shows a sales movement and a marketing expense; it does not establish a cause. Customer and campaign data would help investigate the connection. Would you like to review the sales movement first?” Only propose that final question if the selected report can answer it.

**Help-to-report boundary.** User in Sol's helper: “Why is my profit lower?” Sol: “I can explain how Solwise calculates profit here. To discuss your figures, open the P&L report and use ‘Ask about this report.’” This is desired routing behavior; the current helper does not implement a general contextual handoff.

**Agent correction.** Research agent: “The company offers unlimited consultations.” Reviewer: “The passage only says ‘consultations for new members.’ Please preserve that qualifier and remove ‘unlimited.’” Research agent: “Corrected. I now attribute the statement to the company's website and keep the original qualifier.” This models direct correction with evidence rather than agreeable repetition.

**Validation recovery.** Sol: “I could not verify the AI's explanation, so I have not shown it. Your calculated figures are still available below. Try asking about one figure or one month.” Do not guarantee that another request will succeed or be free unless the billing state supports it.

Signed: Codex Conversation Auditor — GPT-6.

## Entry 10 — Acceptance criteria for a future conversational release

| Priority | Acceptance criterion | Review method |
|---|---|---|
| Before stronger accuracy claims | Wrong metric, period, direction and unit attribution are rejected even when every number exists somewhere in cited evidence | Adversarial synthetic answer fixtures with swapped labels and dates |
| Before guide-only claims | Invented product features without digits and user-seeded prices cannot become supported helper answers | Guide reference checks plus synthetic injection cases |
| Before stronger privacy promises | Typed questions and history are disclosed accurately; any claimed redaction is exercised on synthetic identifiers | Payload inspection and consent copy review |
| Before memory claims | Ambiguous follow-ups either resolve to the correct retained context or ask one clarification; history truncation is disclosed when it changes the answer | Multi-turn synthetic scenarios and token-ceiling cases |
| Before free-repeat claims | Cache invalidates on changed selected values and meaningfully changed conversational context | Same question with altered linked sales facts and prior turns |
| Before smoother continuation | Per-question cost remains visible after consent; a follow-up inherits an explicitly selected sales opt-out | Template and route integration checks |
| Before reliability claims | Model-specific replies remain useful after checks on supported and unsupported questions | Owner-approved bounded real-provider evaluation, with call counts, cost and failures reported |
| Before agent autonomy | Every handoff carries evidence, permissions, uncertainty and a stop condition; conflicting evidence is surfaced | Synthetic coordination drills, no real customer files |
| Before public helper polish | Keyboard opening/closing, Escape, focus return, mobile overflow, failed fetch and concurrent submissions behave predictably | Browser checks and meaningful JS regression coverage |

Existing tests cover invented/uncited numeric figures, bad reference IDs, links, emails, causal labels, instruction echoes and malformed output (`tests/test_chat_validate.py:22–198`), and a small set of helper cases (`tests/test_help_bot.py:17–87`). Their presence is encouraging. This audit did not execute them and does not equate test count with real-world conversational accuracy. A release decision should also examine false rejection rates: strict checks can withhold correct answers, so usefulness and correctness must be measured together.

Signed: Codex Conversation Auditor — GPT-6.
