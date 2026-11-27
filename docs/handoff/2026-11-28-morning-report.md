# Morning report (2026-11-28, overnight run of 2026-11-27, continued)

**Short version:** Stage 1 (agency tiers) is reviewed, fixed, green and waiting in PR aJorge2002/Solwise-V1#53 for you
(not merged: it turns billing on). Stages 2 (first run that wins) and 3 (find anything) are released on solwise.org.
Stages 4 to 11 are not started: the run stopped at a stage boundary with the 5 hour limit at 64%, because Stage 4 would
have hit the 90% stop halfway. Next: `docs/handoff/2026-11-28-overnight-continue.md`.

## Stage by stage

| Stage | State |
|---|---|
| 1 Agency tiers | PR #53, not merged. Review: 1 Critical, 6 Important, all fixed test first. Suite 7140 passed, 0 failed (with main merged in). |
| 2 First run that wins | Released: merge `7be4b71` (PR #54). Backup `solwise-backup-20261127T094940Z.tar.gz`. crm.db now v14. |
| 3 Find anything | Released: merge `d4adac9` (PR #56). Backup `solwise-backup-20261127T101946Z.tar.gz`. |
| 1 Agency tiers | Released with the owner: merge `59b1b75` (PR #53). Stripe tier prices are set (live) and the webhook is healthy: plans can be bought. |
| 4 Leads pipeline | Released: merge `47afe6f` (PR #59). outreach.db v6. |
| 5 One inbox | Released: merge `d8b1b50` (PR #61). crm.db v15. |
| 6 Polish | Released: merge `612b4b4` (PR #63). |
| 7 Monthly client reports | Released: merge `3c6a636` (PR #65). crm.db v16. |
| 8 to 11 | Not started (usage at 84%). Next: `docs/handoff/2026-11-28-overnight-continue.md`. |

Health after each deploy: container healthy; /healthz, /, /login, /signup 200; /agency, /app, /work/outreach 302;
https://solwise.org/healthz 200; 0 error lines in the app log.

## Stage 1: what the review found and what changed (PR #53)
- Critical: tier payers were still held to the beta AI caps ($1 in total) on lead searches. Fixed: the ledger lifts them
  for lead search calls when the account works in an agency with a plan.
- One grant hid another (your forever Agency Pro grant would have hidden a Growth grant). Fixed: looked up separately.
- Buying from a second agency you own paid for the first. Fixed: refused, naming the first agency.
- Archive, add, restore beat the client limit. Fixed: restoring needs a free place.
- A lapsed or downgraded agency could not stop work or record an opt out. Fixed: stop, opt out, archive, delete and turning
  things off always pass.
- The AI receptionist, text back, the phone app invite and a Won price opened on Leads. Fixed: each needs its plan.
- Change plan led to a page saying "No active plan". Fixed: Change plan opens Stripe billing management.
- Left for you (minor): a payment that fails at the end of the trial removes access at once; two members starting
  searches at the same moment can both pass the monthly leads check; an agency member with no plan posting on Leads is
  sent to the owner pricing page; with no plan an agency can read Pro pages while a Leads payer gets "locked" on them; a
  new account gets a new trial; an agent request a member approves can restore an archived client without the limit.

## Stage 2: first run that wins (live)
- Get started card on Today for owners and admins: Find your first leads, Send your first email, Add your first client,
  Turn on an AI agent or booking. Each ticks from real data; "Hide this" hides it for good.
- Try it with sample data: "Valley Plumbing (Sample)" with customers, a waiting conversation, two bookings, a paid invoice
  and a results report. It never sends (messages, notices, invoice emails), takes no retainer or pay link, never counts
  toward limits or totals, and one press removes it.
- Empty states on Customers, Answer, Calendar and Money say what goes there with one action.
- Click path: sign up to first email drafted in 6 presses.

## Stage 3: find anything (live)
- Ctrl K (Cmd K) or the new Search button in the top bar opens one box over clients, customers, conversations, invoices,
  your own leads and pages. Arrow keys, Enter, Escape. Only what the member may see; words never go into addresses.

## Rulings I made (check these)
1. Stage 2 added crm.db v14 (`agency_onboarding`): the sample needs a real mark so Remove can never delete a real client.
2. The sample's invoice is numbered below every real one (real numbers start at 1001).
3. Get started is for owners and admins; staff do not see it.
4. Search is a POST so words stay out of addresses and logs; it shows at most 20 results, 8 per group.
5. Search offers Money, Agents and Leads only when they are switched on here, like the sidebar.

## Not checked
Signed in on the server; the search box in a real browser on the live site (markup, roles and script ids are tested, the
script was syntax checked, the page was screenshotted); a real Stripe checkout or webhook; a real phone.

## Your to do list
1. Review and decide PR #53 (agency tiers). After merging and deploying: grant yourself the forever plan
   (`python -m gambit.billing.admin grant --user-id <id> --plan agency_pro --forever`), then open your agency pages.
2. Try Get started, the sample data and Ctrl K signed in.
3. Continue the run with `docs/handoff/2026-11-28-overnight-continue.md` (Stage 4 onward).
4. Already on your list: Maps "Finish account setup" for the restricted Places key; Meta app review and Google Business
   Profile API access for automatic posting; Google Ads developer token.
