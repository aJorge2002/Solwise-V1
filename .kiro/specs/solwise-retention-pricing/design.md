# M9.1 Retention and M9.2 Pricing (spec, 2026-10-12)

Status: draft for owner approval. No code until approved. Builds on M8 (`/areas`).

## Goal

Turn the Customer Retention and Pricing cards from "what the file holds" into "what to do about it", using only the
owner's sales file (and the P&L margin, where held). Every number shows its working and its rows. Nothing is predicted
or promised: findings are worded as what happened and what is worth checking or testing.

## Where it lives

- Two pages: `/areas/retention` and `/areas/pricing`, using the same file pickers as `/areas` (latest by default).
- The Retention and Pricing cards on `/areas` get a "See the full retention analysis" / "See the full pricing analysis"
  link. Their strongest findings can also appear in `/areas` top findings (still at most 3 overall).
- Signed in only, owner's data only, `no-store`. No AI, no new storage, no migration. Pure builders:
  `insights/retention.py` and `insights/pricing.py`.

## M9.1 Retention (needs a detail sales file with customer names or codes and dates)

1. **Who is active, at risk or lapsed**, as of the last date in the file. The cut-offs come from the business's own
   rhythm: the typical gap between a customer's visits (median days between repeat purchases, from customers who bought
   2+ times).
   - Active: last purchase within 1.5 x the typical gap.
   - At risk: between 1.5 x and 3 x.
   - Lapsed: more than 3 x.
   - With fewer than 5 repeat customers the typical gap is not trusted, and fixed windows are used instead: active within
     30 days, at risk 31 to 60, lapsed after 60 (the same as a 20-day typical gap). The page says which was used and why. (Decision D2.)
2. **Who to contact first:** the at-risk and lapsed customers with the highest past spend (top 10), with last
   purchase date, visits and total spent. Names are the owner's own data, already stored for their account only; if
   names were deleted, codes are shown.
3. **New vs returning sales by month:** for each month, sales from first-time customers and from customers who had
   bought before.
4. **Do customers come back? (monthly groups):** customers grouped by the month of their first purchase; for each
   group, the share who bought again in each later month. Needs 3+ months of data; otherwise the page says so.
5. **Not counted:** sales with no customer named (walk-ins) are left out of every retention figure, and their share of
   sales is stated at the top.

Findings (shown at the top of the page, and eligible for `/areas` top findings):
- "N customers who used to spend $X a month have not bought in Y days" (at-risk + lapsed spend, when > 10% of sales).
- "Most new customers do not come back": under 20% of a month's new customers bought again within 2 typical gaps
  (only for months that have had that much time to pass).

## M9.2 Pricing (needs item and amount; quantity for most of it)

1. **Price history per item:** average price per month (amount / quantity), with quantity sold. Months where the
   average moved 5% or more from the month before are marked as a price change.
2. **What happened after each price change:** for each marked change, quantity per month in the months before and
   after (same number of months on each side, up to 3). Worded as what happened, never as cause.
3. **Why sales changed between two periods (price, volume, mix):** comparing the first and the last full month held
   (or the owner picks two months), sales change split into three parts that add up exactly:
   - volume: more or fewer items sold at the old prices and old mix;
   - mix: a shift toward dearer or cheaper items;
   - price: the same items selling at different prices.
   Items sold in only one of the two months are shown as "new or dropped" and kept out of the split. (Formula listed
   on the page.)
4. **Discounts:** share of sales that were discounted, average discount, and the items discounted most.
5. **What a price change would mean (arithmetic, not a forecast):** "At last month's quantities, 1% more on [item]
   would add $X a month." With a P&L held, the same is shown against gross profit. Labelled as arithmetic that assumes
   nothing else changes. (Decision D4.)
6. **Prices worth testing** (rule-based, worded as "consider testing", never "raise your price"):
   - an item whose quantity held steady (within 10%) after a past price rise;
   - a top-5 item with no price change in 6+ months;
   - an item discounted on more than 30% of its sales.

Without quantity, sections 1, 2, 3 and 6 say "this file has no quantity column, so prices cannot be worked out" and
name the export that has one; discounts (4) still show.

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | Two pages under `/areas`, pure builders, no AI, no storage | Yes |
| D2 | Active / at risk / lapsed from the business's own visit rhythm (1.5x / 3x the typical gap), fixed 30 / 60 days with fewer than 5 repeat customers | Yes |
| D3 | Show at-risk and lapsed customers by name (top 10 by past spend) on the owner's own page | Yes |
| D4 | Show the "1% more" arithmetic, clearly labelled as not a forecast | Yes |
| D5 | A price change = the monthly average price moved 5% or more | Yes |
| D6 | Retention first, then Pricing, with a stop for your review in between | Yes |

## Testing

- Builders: one test per rule, boundaries exact (1.5x and 3x, 5 repeat customers, 5%, 10%, 30%), the price/volume/mix
  parts always add up to the total change to the cent, walk-ins excluded, names deleted -> codes, no quantity -> the
  sections say so (never zero or guessed), short files (under 3 months) say so.
- Web: signed out -> login; Bob gets 404 on Alice's uploads via the pickers; links from the `/areas` cards; no-store.
- Synthetic fixtures: a cafe with 6 months of sales, regulars who stop, a price rise on one item, discounts.
- Browser pass at 1280 and 375. Mutations on the cut-offs, the mix split and the owner filter.
