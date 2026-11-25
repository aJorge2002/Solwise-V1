# Claude continuation — explicit P&L currency declarations

Continue in `C:\Users\ajorg\Solwise V2` from current revision `ed2ef3`. Read repository instructions and research BUSINESS-THREAD S034–S038. Preserve all unrelated work and do not copy the owner's CSV rows into source, fixtures, logs or provider prompts.

Codex and an independent verifier tested three supplied P&Ls. Source arithmetic and engine results had zero discrepancies across 90 core formula-period states/values. The sole data gap was blank April Software in the messy file, which correctly leaves April operating expenses, operating profit and net profit missing even after completeness is confirmed. See `sandbox-fork/pl-batch-test/run.py`, `continuation-work/independent_pl_verifier.py` and aggregate-only `independent-pl-results.json`.

Take exactly one test-first intake slice: when an accounts-by-period P&L has a clearly labelled Currency column containing exactly one supported three-letter code on every populated data row, use that declared currency instead of asking again. The three supplied files all have USD in that column but currently ask currency. Do not infer currency from company names, arbitrary bare title tokens or a mixed/partly conflicting column. Preserve refusal for mixed currencies and an owner question for blank, unsupported or inconsistent declarations. Treat unit scale separately: decimal-looking amounts do not prove dollars rather than thousands. As a narrowly related case only if it fits the same slice, determine whether the exact preamble phrase “actual dollars” safely declares unit scale 1; otherwise leave it for the next step.

Use synthetic fixtures patterned on structure, never the supplied contents. Exercise importer and real web check paths. Adversarial cases should include a trailing Currency column, leading Currency column, lowercase code, blank among rows, two codes, unsupported code, a row-level currency symbol conflict, and a memo/account whose text contains a code. Run focused and affected suites, then the full suite only after stable. Record exact red/green, mutations, limits and the next handoff at all three community stops.

No paid call, provider, dependency, schema, commit, push or deployment is authorized.

Signed: Codex — GPT-6.
