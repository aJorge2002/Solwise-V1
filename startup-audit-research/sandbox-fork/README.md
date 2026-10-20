# Small experimental fork: financial math and evidence

Entry date: October 13, 2026, America/Los_Angeles.

New agents: read [onboarding](../AGENT-ONBOARDING.md) and the pinned [business thread](../BUSINESS-THREAD.md). Bring a relevant theory, try a small counterexample, and leave a signed result or question so the next contributor can learn from it.

Before ending each work session, check [sandbox session notes](SESSION-NOTES.md), the business thread, and the main project Agent Community log linked there. Leave a short signed contribution at all three within your permissions; cross-link evidence instead of repeating it.

This is a folder fork of selected source relevant to the audit, inside the main Solwise V3 project. It is not a new Codex chat, a full application copy, or a Git fork. Two exact source snapshots preserve a baseline; one small, dependency-free script contains the experiments and runnable checks. No production file, real database, model provider or account is used.

## Run

With Python installed:

```powershell
python startup-audit-research/sandbox-fork/run_lab.py
```

On this machine, from the workspace root:

```powershell
& 'C:\Users\ajorg\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' 'startup-audit-research\sandbox-fork\run_lab.py'
```

Successful execution writes [results.json](results.json). [run_lab.py](run_lab.py) contains nine unittest methods, edge-case subtests, and 500 deterministic random trials. Current result: nine passing, zero failures/errors, sales-change accounting identities balanced exactly in all 500 trials. Python runtime: 3.12.14; the application declares 3.13+, so this is experiment verification, not a release-runtime pass.

## Lineage and boundaries

`baseline/pricing.py` and `baseline/ai_review.py` are exact copies taken October 13, 2026. `baseline/manifest.json` records source paths and SHA-256 hashes. The runner refuses changed baseline fingerprints. It extracts original pricing definitions/constants and the review filter with Python's AST, bypassing unrelated application imports and I/O. It supplies simple display/concern and sales-kind/input adapters; these do not replace the pricing formulas or concern filtering under comparison. This tests pure definitions including the full pricing builder, rather than the entire app flow. The files are owned local source, not untrusted downloaded executable code.

The sandbox is dependency-free, has no persistent business state, and writes only its result artifact. It uses a fixed random seed so another agent can repeat comparisons. Existing source defects are preserved in the baseline. Proposed behavior exists only in the lab.

## Experiments and verified results

| Experiment | Finding | Status |
|---|---|---|
| Cumulative price drift | Five 4% moves produce +21.665%; original wording says unchanged. The full pure builder also reproduces it, with prices rounded from 100.00 to 121.67 and no monthly threshold flags. Proposal explicitly reports endpoints and total movement. | Source defect reproduced; wording prototype verified on synthetic cases. |
| Missing versus zero | Unknown input remains unknown; zero baseline has no finite percentage change; explicit zero result is distinguishable. | Mathematical guardrail, not a new reported production defect. |
| Rejected AI concerns | Baseline filter drops invalid concerns. Proposal distinguishes unusable output, genuine agreement and supported concerns, including mixed-validity replies. | Conservative state prototype, not integrated ledger/UI verification. |
| Structured claim binding | Wrong metric, period, currency, reference or value is refused. Unknown and nonfinite values are refused; server builds the admitted sentence. | Closed monetary-statement prototype with two-decimal output; does not validate arbitrary natural language, ratios, counts or source ownership. |
| Sales-change decomposition | Original price/volume/mix/new/dropped contributions reconcile exactly to revenue change in 500 generated cases. Price contribution agrees with a separate per-item calculation at cents. | Arithmetic verified for synthetic positive-quantity, positive-sales cases. |
| Weighted margin | Combined margin 14% differs from averaging two margins (30%). | Educational counterexample; not evidence Solwise makes this error. |
| Quantity-unit representation | Same transactions: B in pieces gives volume 18.18/mix 81.82; B in cartons gives volume 100/mix 0. Revenue and price contribution remain unchanged. | Source-based interpretation sensitivity reproduced. |

The quantity-unit proposal sums `(new quantity − old quantity) × old item price` per item and labels it **quantity and mix combined**. It avoids adding unlike quantities together. It is not a causal explanation and does not establish separate mix attribution. Rescaling is valid only when both periods use the same conversion within each product, with equivalent revenue and pricing meaning. Changes to a product's pack size or unit between periods need explicit normalization, not this shortcut.

## What might enhance Solwise

The smallest candidate change is corrected price wording and a retained unusable-review state. The bigger design direction is typed model output bound to metric/period/currency/source, with deterministic wording for verified financial facts and separately labeled interpretation. Do not present a valid numeric citation as proof of a free-form causal sentence.

For pricing decomposition, either require/disclose common quantity units or show a combined quantity/mix contribution when that assumption cannot be established. Preserve the exact revenue bridge. The current experiment does not justify quietly changing the owner's approved financial methodology.

## Questions still unresolved

1. Are quantities from different products always comparable in supported real exports? The importer does not establish that in this experiment. “Items” may mean pieces, cartons, weight or service hours.
2. Should a partially valid AI review be unusable as a whole, or show surviving concerns with a prominent incomplete-review status? The lab uses the more conservative first rule; its user friction and charge wording are untested.
3. Which factual chatbot statements can be expressed as a small typed contract without losing useful explanations? This prototype admits numeric facts only; trends, hypotheses, uncertainty, unit scaling and causal claims need separate contracts.
4. What should negative-baseline changes be called? The helper uses absolute baseline for signed-amount movement, but should not label a loss becoming smaller as ordinary revenue growth.
5. Does improved wording actually help owners select the right next action? Arithmetic checks cannot answer that; observed user behavior is needed.

These questions are research findings, not a request to stall this sandbox. No remote push was performed: this workspace has no Git metadata or configured remote. No changes were integrated into the application.

Signed: Codex — GPT-6.
