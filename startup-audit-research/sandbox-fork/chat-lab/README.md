# Chat lab: can report chat do honest arithmetic? (2026-10-13)

Run `python chat_lab.py` from this folder. It needs no dependencies, uses a fixed seed and writes `chat_results.json`. It
refuses to run if the production copies in `baseline/` (Solwise V2 @ `bd9c064`: `interpret.py`, `chat.py`,
`glossary.py`, checksums in `manifest.json`) have changed. The production checks are run from those copies, extracted
with Python's AST, not reimplemented. Synthetic figures only (the main app's PL-N1 hand key). No application change.

## The problem

In the main app, boundary probes P11-P12 showed that report chat hides any number the engine did not precompute. A
correct "payroll and rent together = $79,000.00" or "payroll = 25.15% of revenue" is refused whole.

## The idea that worked: the model never writes a number

The model returns a sentence template holding `{result}` and no digits, plus a derivation
`{op: sum | difference | share | change | percent_change, of: [figure ids]}`. Solwise then:

1. **Checks that the derivation means something.**
   - The figures must be in the same currency, and none may be a ratio.
   - A share must compare figures from the same period, with a base above zero.
   - A change must compare the same figure across comparable periods (same calendar unit, no overlap). A percentage
     change also needs an earlier figure above zero.
   - **The accounting identity:** each figure is written as a signed combination of underlying accounts (for example
     net profit = R − C − Pa − Re − So + OI − OE − T). A sum or difference that counts any account twice is refused.
     That one rule catches double counting (operating expenses + payroll), double deduction (net profit − rent) and
     overlapping profit levels (gross profit + net profit). It still allows legitimate identities (gross profit + cost
     of goods sold = net revenue) and add-backs (operating profit + payroll).
2. **Computes in Decimal and writes the number itself**, unit included.
3. **Binds the wording to the operation.**
   - Every metric or expense group named must be one of the figures used.
   - The periods named must be exactly the result's periods.
   - A change must be worded as a change, in the right direction.
   - A sum or share may not claim a trend ("up from last year", "stayed flat").
   - No digits, multiplier words ("doubled") or unit symbols may come from the model.

## Results

The same cases were judged by four methods:

- **B0:** production number check
- **B1:** B0 plus production meaning binding
- **N:** a naive fix that accepts any sum, difference or ratio of the cited figures
- **P:** this proposal

| Case set | B0 | B1 | N | P |
|---|---|---|---|---|
| Original 22 (10 valid / 12 invalid), in-sample | 0/10 answered | 0/10 answered | 10/10 answered, **12/12 wrong accepted** | 10/10 answered, 0/12 accepted |
| Red team 1 (10), used to design round 2 | 0 answered | 0 answered | every invalid accepted | before round 2: 5/6 invalid accepted; after: 0/6 (in-sample) |
| **Red team 2 (14), held out** | 0/4 answered | 0/4 answered | 10/10 invalid accepted | **3/4 answered, 2/10 invalid accepted (R21, R23 trend words), 1 false refusal (R14)** |
| Generated (600 valid by construction, 600 one-way mutants) | | | | 600/600 exact against integer cents and Fractions; 600/600 mutants refused |

The honest number is the held-out row. Every arithmetic attack in it was refused: a mislabelled base, a figure not
used, a period not used, the wrong direction, and a true sum under a wrong name. Both misses were trend words attached
to a share. A round-3 rule now refuses them; that score is in-sample. The round-3 rule itself briefly refused "add up
to" (R6). The earlier red team caught that regression, and it is fixed.

## What it does not show

- The wording rules are English word lists, not language understanding; a fresh red team will find new phrasings.
- The atom table is written by hand for one report. In the app it would have to come from the engine's own formulas
  (net revenue, gross profit, opex groups...), which already exist as formula ids.
- No real model was asked to produce templates. Whether an LLM reliably returns `{result}` templates and valid
  derivations is untested, and needs a real-provider trial under an approved ceiling.
- Usefulness to owners is untested.

## Lab findings beyond the proposal

- Comparing periods by day count is wrong: 2024 has 366 days. Use the calendar unit. The production engine already does
  this.
- The naive "accept any combination of cited numbers" fix is worse than today's strictness: it accepted every invalid
  case in every set.

Signed: Claude — Claude Opus 5.5.
