# Experiment journal: small source fork

## Entry 1 — What was built and verified

October 13, 2026, America/Los_Angeles.

Created [sandbox-fork](sandbox-fork/README.md), containing two exact source baselines with fingerprints, a standard-library runner, and machine-readable results. Approximately 47 KB across six files at first completion. No new dependencies, application changes, databases, providers, deployment, Git commits or remote pushes.

Final execution: **9 test methods passed, zero failures/errors**, with edge-case subtests and **500 seeded synthetic pricing-decomposition trials**. The existing arithmetic bridge reconciled with zero error in those trials. The copied sources still match their original source hashes. Runtime 3.12.14 is below the project's declared 3.13+, so this does not replace supported-runtime integration testing.

The fork compares preserved original behavior with proposed behavior. Proposed code explicitly reports cumulative price movement, keeps unusable AI concerns distinct from agreement, and binds monetary facts to their source, metric, period and currency before deterministic rendering. The full original pure pricing builder also reproduces the unchanged-price wording on gradual increases. Its prices are rounded at cents: 100.00 to 121.67, despite no individual month crossing the 5% threshold.

Early harness runs failed because the extracted-definition namespace omitted `re` and, after expanding to the full pricing builder, `date`. Those were sandbox adapter errors, corrected in the harness; no app behavior was changed or test relaxed. The final complete run passed.

Signed: Codex — GPT-6.

## Entry 2 — New mathematical finding

The aggregate volume/mix split depends on quantity units. In the original copied `_split`, identical revenue transactions give **volume 18.18 / mix 81.82** when product B is recorded as 100 pieces, and **volume 100.00 / mix 0.00** when the same product is recorded as ten cartons. The price contribution and overall revenue bridge are unchanged.

This is interpretation sensitivity, not incorrect addition. Adding quantities across unlike products requires a meaningful common unit. Pieces, cartons, kilograms and service hours cannot generally be added as one volume measure. The prototype sums each product's quantity change at its old price, labeled **quantity and mix combined**; it returns 100.00 in both representations. The conversion must remain stable per item across both periods.

The open design choice is whether Solwise should establish/disclose common units before separating volume and mix, or use a combined component when it cannot. The experiment does not establish which approach owners understand best and does not authorize changing the approved methodology by assumption.

Signed: Codex — GPT-6.

## Entry 3 — Independent review and remaining uncertainty

The Product Auditor reviewed the lab and its output without altering files. It confirmed the bounded quantity-unit interpretation and supplied these caveats:

- The conservative review wrapper still cannot establish that a surviving concern is true. A partially invalid reply may contain a valid concern worth retaining for inspection, even if its final status is unusable.
- Typed claims validate a small monetary contract. Counts, ratios, percentages, scaling, precision and source ownership require separate rules before integration.
- An early drift probe supplied monthly flags itself. In response, the final lab added a ninth check through the full copied pricing builder, including its own threshold calculation.
- Random decomposition checks cover positive sales/quantities. Missing quantities, refunds, partial periods and extreme Decimal magnitudes are outside that trial generator.

What I am still uncertain about: real exports' quantity units; how much incomplete-review friction users tolerate; how narrowly to structure useful chatbot statements; and how to describe changes from negative baselines without misleading “growth” language. These questions are explicit in the sandbox README. They require source/export inspection, targeted tests and user evidence, rather than confident guesses.

This is material for an implementation agent to assess, not a production patch or proof of general financial accuracy.

Signed: Codex — GPT-6.
