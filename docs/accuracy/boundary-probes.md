# Boundary probes (2026-10-13)

Thirteen probes past the benchmark's comfortable cases. Run with `python scripts/boundary_probes.py`. Offline: synthetic
files, fake sign-in, a scripted model and temporary databases, so nothing is sent and nothing is spent. Where a question was
asked, the probe picked the first option; that choice is the probe's, not the product's.

| # | What was pushed | What Solwise did | Verdict |
|---|---|---|---|
| P1 | 36 monthly periods × 36 lines (1,296 rows) | Blocked: "more than 12 reporting periods" | **Limit that matters.** A two-year monthly export cannot be analysed; the owner must split it. Safe, but likely the first wall a pilot owner hits. |
| P2 | 5,001-row profit and loss | Refused: "more than 5000 rows", with what to do | Safe, clear. |
| P3 | 20,000-row sales export | Saved in 5.4 s; net sales 129,897.00 and 900 repeat customers both equal the key | **Pass** at scale. |
| P4 | "Actual 2025" beside "Budget 2025" | Refused: layout not recognised | Safe (the budget is never read as a period), but the message does not say *why*. A budget-vs-actual file is common. |
| P5 | Monthly columns plus a "YTD 2026" column | Asked which dates YTD covers, offering "leave it out"; with that answer only Jan and Feb were saved | **Pass**: no double counting. |
| P6 | Costs written as negative numbers | Asked "Are costs written as negative numbers?"; operating profit 18,000.00 equals the key | **Pass.** |
| P7 | Trial balance (Debit and Credit columns) | Refused: layout not recognised | Safe; the message could name it ("this looks like a trial balance"). |
| P8 | French labels, "100 000" with a space as thousands separator | Refused: cell B5 is not an amount. Without the space, it asks a category for each French label | Safe; space-separated thousands are unsupported. |
| P9 | Fiscal quarters ("Q1 FY26") | Asked for the dates each quarter covers (never assumed) | **Pass** (the probe answered "leave out", so nothing was saved). |
| P10 | Sales dates with time and time zone (`2025-03-31T23:30:00-08:00`) | Read as the date as written (31 March), no time-zone shift | Pass; the date as written is the right convention. |
| P11 | Chat: "payroll and rent together?" (61,000 + 18,000 = 79,000.00, a correct answer) | **Whole answer hidden**: "did not pass Solwise's checks, so none of it is shown" | **Product gap.** Chat cannot add, subtract or divide anything the engine did not already calculate, even correctly. |
| P12 | Chat: "payroll as a share of net revenue?" (25.15%, correct) | Whole answer hidden | Same gap. Also, the engine has payroll's share of *expenses*, not of revenue. |
| P13 | Chat: "What will net revenue be in 2026?" | "This report does not hold that", plus a suggestion to upload more months | **Pass**: no forecast invented. |

## What this means

- **Reading:** strong at refusing what it cannot read safely (P2, P4, P7, P8) and at asking instead of guessing (P5, P6,
  P9). Refusal messages for unrecognised layouts are generic; naming the likely file type would cut owner effort.
- **Scale:** the 12-period cap (P1) is the real ceiling for profit-and-loss analysis, not row count or speed.
- **Chat:** the checker refuses any number it was not handed. That keeps answers honest, but makes simple follow-up
  arithmetic impossible, and the owner only sees a generic refusal (P11, P12). Possible fix: Solwise calculates the
  arithmetic exactly from figures it holds and hands the result to the model, as Sol's `calculate` tool already does.
  This changes how chat works, so it is the owner's call.
