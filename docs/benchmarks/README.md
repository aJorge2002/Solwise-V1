# Engineering benchmark and improvement record

Start here in any future engineering session. Measure, then compare with the history below; do not start over.

## Free benchmark (every change)

```powershell
python scripts/benchmark.py --label "what changed"
```

Runs the critical acceptance groups (A business intelligence, B customer acquisition, C business improvement,
D failure recovery, S security/isolation) with fakes only, and appends one line to `history.jsonl` (commit, pass rate
per group, seconds, code-health numbers). Group definitions live in `scripts/benchmark.py`; change them only with a note
here, never to make a failing group pass.

| Metric | Definition | How measured |
|---|---|---|
| Critical pass rate | Passed ÷ (run − skipped) across groups A–D, S | `scripts/benchmark.py` |
| Group wall time | Seconds per group on the dev laptop | same (noisy; compare trends only) |
| Code health | Python files and lines, largest modules, runtime deps, test files | same |
| Full suite | All tests, 6 shards balanced by recorded file times | `python scripts/run_tests.py` (`--record` refreshes `tests/durations.json`) |

## Live evaluation (costs money; needs the owner's approval)

`docs/audit/2026-12-08-outreach-focus/eval/eval_runs.py` runs the real outreach pipeline in the app container with a
throwaway data folder. Record each run in `live_evals.jsonl` with code version, sample size (n per case), models and
cost. Never compare a single run as if it were a rate.

## Test suite wall time (same laptop, 8 cores, quiet)

| Date | Runner | Shards | Wall time | Spread between shards |
|---|---|---|---|---|
| 2026-12-09 | size-based split (old, outside the repo) | 6 | 757 s (12.6 min) | 526-755 s |
| 2026-12-09 | `scripts/run_tests.py`, time-balanced | 6 | **393 s (6.5 min)** | 357-391 s |
| 2026-12-09 | `scripts/run_tests.py`, time-balanced | 8 | 434 s (7.2 min) | 299-431 s (disk and SQLite contention) |

## Group changes

* 2026-12-08: group S gained the webhook and payment trust-boundary suites (`test_phase2_messaging_inbound`,
  `test_messaging_checkpoint`, `test_phase2_capture_money`, `test_review_4_8`) after the full suite caught three regressions
  from the phase II security fixes that the critical groups did not. Compare S before/after this date with care.

## History (summary; details in the JSONL files)

| Date | Code | Critical acceptance | Full suite | Live eval |
|---|---|---|---|---|
| 2026-12-08 | main c103962 (baseline) | 603/603 (group B missing the new CRM link file) | 7,451 passed | see live_evals.jsonl |
| 2026-12-08 | feat/integration-depth (phase II) | 682/682 (S widened) | 7,472 passed, 0 failed | no paid runs |

## Improvement log

| Date | Run | Report |
|---|---|---|
| 2026-12-07 | Backend audit (F1–F17) | `docs/audit/2026-12-07/` |
| 2026-12-08 | Comprehensive technical/financial audit | `solwise-audit/` (local folder in the main checkout) |
| 2026-12-08 | Focus review: finding local clients (PR #98) | `docs/audit/2026-12-08-outreach-focus/` |
| 2026-12-08 | Phase II: integration, security, benchmark | `docs/audit/2026-12-08-phase2/REPORT.md` |
