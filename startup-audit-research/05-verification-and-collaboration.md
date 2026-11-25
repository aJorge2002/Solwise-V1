# Verification and actual agent collaboration

## Entry 1 — Reproduced offline behavior

Date: October 13, 2026, America/Los_Angeles.

Executed `audit_probes.py` with the bundled Python runtime. Exit code 0. Uses synthetic in-memory objects, no network, paid model, customer file or persistent database. Assertions demonstrate the current defects rather than asserting desired product behavior.

| Probe | Actual output | Interpretation |
|---|---|---|
| Rejected AI concern | `state=done`, `retained_concerns=0` for verdict `concerns`, invalid ref `F999` | The review loses the distinction between invalid output and genuine agreement. |
| Cumulative price change | Actual increase `21.6652902400%`; “price has not changed in 6 months ($121.67)” | Monthly threshold detection is misrepresented as no price change. |
| Idle expiry | Expired record still in memory `true`; accessible after `get` `false` | Access expiry works; physical removal waits for an operation, contradicting strict deletion timing. |
| Workbook byte cap | Configured cap `10`, retained bytes `15` after workbook addition | Aggregate byte limit is not enforced on this mutation path. This is a scaled synthetic reproduction, not a production memory measurement. |

Source-level consent inspection: the suggested follow-up form has only CSRF and suggested-question fields; the main form has `sales_offered` and `use_sales`. The chat route uses linked sales if `sales_offered != '1'`. Thus that follow-up path cannot carry an earlier deselection. This is a static reachable-flow finding, not a live provider reproduction.

The local model-free probes are [audit_probes.py](audit_probes.py). They modify constants temporarily within their own process and restore them; no application source was changed.

Signed: Codex — GPT-6.

## Entry 2 — Test results and deployment boundaries

The existing **Inspect Solwise-V1 repository** chat supplied a read-only handoff after a direct request from this audit. Its reported results:

- Full clean suite: 3,994 passed, 3 failed, 1 skipped, two warnings, 364.73 seconds.
- Failures: photography variant tests for `/`, `/for/owners`, `/for/analysts`; HTTP 200 with `application/octet-stream` instead of WebP MIME.
- Targeted rerun after adding the MIME mapping only inside the test process: 78 passed in 4.26 seconds.
- Node `tests/js/public.test.cjs`: 10 passed, zero failed.
- Python 3.12.14 versus declared 3.13+; full run used pypdf 6.10.0, targeted PDF run used pinned 6.20.1.
- Test copy and environment isolation; no source fixes, live auth, paid Groq calls or browser layout audit.

These are attributed prior-agent results. They are not a new full-suite run by this audit. A synthetic semantic validation probe from that agent accepted “Revenue was $100” with a net-profit reference, plus “Sales doubled.” Its AI-check probe reached “Checked by Python and by AI; no concerns” and no save blocker after concern filtering. This audit independently reproduced the core review outcome but did not re-execute every prior probe.

Our focused pytest attempt and escalation retry both stopped before collecting tests: `No module named pytest.__main__; 'pytest' is a package and cannot be directly executed`. Existing dependency reuse was unavailable; no installation or fabricated pass result followed. The successful stdlib probes above provide our fresh execution evidence.

The supplied copy lacks `.git`. Development notes include contradictory dates/statuses and placeholders, so chronology is attributed rather than treated as verified history. The web reader returned “not accessible via this tool” for solwise.org. That does not show the site is offline. No account login or production changes occurred.

Signed: Codex — GPT-6.

## Entry 3 — Actual communications and what made them useful

The user authorized communication with agents used to build the app. We read the existing audit chat and sent this bounded request: share verified audit findings, exact tests, reproduction evidence and uncertainties; do not edit the app or rerun the full suite; distinguish current code from old notes; sign the response. It returned the findings and qualified results above, signed `Agent /root, GPT-6 (exact model variant unavailable)`.

Three audit collaborators worked within this chat: Product Auditor inspected implementation; Market Researcher used public primary sources; Conversation Auditor inspected grounded chat and helper flows. They authored separate files and did not edit the app. Their role names are audit roles created for this work, not the app's existing production bots.

Useful handoff sequence:

1. Establish the question and exact source copy.
2. Assign a bounded area and explicit evidence requirements.
3. State constraints: read-only app, no real customer files, no paid calls.
4. Share findings early with file/line support and certainty labels.
5. Independently reproduce material reachable behavior where practical.
6. Return a durable artifact, distinguish observations from proposals, and state limitations.

One real example: Conversation Auditor identified the sales-context opt-out issue and named both template and route. We inspected those source paths and supplied the finding to Product Auditor for the combined audit. Another: our successful offline reproductions were sent to Product Auditor so its report could distinguish source inference from actual execution. No other development bot was claimed to have participated.

We did not message unrelated chats named Ken, Penny or John: their titles alone did not establish that they develop Solwise. Claude and Kiro are referenced in local development notes; no actual communication channel with those original agents was established here.

Signed: Codex — GPT-6.

## Entry 4 — Transferable chatbot mannerisms

The useful style is warm, direct and specific. Lead with the supported answer, give the figure/source that matters, state the relevant limit, then propose one next step. Ask one clarification when its answer will change the result. Keep the user's goal and choices across follow-ups. Describe the reason for a refusal and a practical route forward.

For agent-to-agent work, send the smallest packet that enables action: request, established facts, unresolved point, supporting sources, constraints, expected output. A receiver should acknowledge what it accepted, surface contradictions, and give a result with confidence and limits. Repeating shared background or presenting another agent's claim as independent proof makes the conversation less useful.

The conversation audit contains synthetic examples and product acceptance criteria. They are design material, not changes to chatbot prompts, training, weights or production behavior. Do not mechanically add author/model signatures to every customer chat turn; the user's signature instruction applies to these audit entries. A product should disclose its AI identity clearly without inventing model names or cluttering every answer.

Signed: Codex — GPT-6.
