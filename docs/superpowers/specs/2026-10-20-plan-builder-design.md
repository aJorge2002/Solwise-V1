# Plan Builder: plans built from blocks, with a real ROI (design, 2026-10-20)

Owner's request: "Use [the PM and systems analysis course material] to help make business plans. Almost like a lego they build.
Super interactive but super easy. And REALLY gives an ROI. ... Make it end-to-end inside of the workspace." The owner skipped
questions ("research what would work ... just make it"), so every call below is the builder's (Claude's), made from the
research summarized in section 9 and from the course digest (section 8).

## 1. Intent

A small business owner facing a decision (hire someone, raise prices, run ads, buy a machine, add a product, cut a cost, stay
open later, borrow to grow) builds a plan by snapping blocks together. Each money block has 2-4 plain inputs, and the plan shows
the payback, ROI, cash needed and "what has to be true" live as they type. The same plan then becomes tasks, calendar check-ins,
monthly actuals against the plan, and a wrap-up with the real ROI: the five project stages from the course (Start, Plan, Do,
Track, Close) inside the Workspace the owner already uses.

Why it is worth something: owners don't plan because spreadsheets and finance words are slow and opaque, and most planning
tools stop at a document. This one starts from the owner's own figures (gross margin, monthly sales, average sale from their
saved reports), tells them in one line whether the idea pays, which number matters most, and then tracks whether it did.

## 2. Goals, non-goals, anti-goals

Goals
- Start a plan in two clicks from a kit (8 common decisions + blank), already filled with sensible defaults and the owner's figures.
- Blocks: add from a palette, edit inline, reorder by drag (and by buttons/keyboard), remove. Every change recalculates at once.
- Results that an owner believes: payback month, net gain, ROI, cash needed up front, a 12/24/36-month chart, Cautious / Likely /
  Hopeful views, "this still works if you get at least X% of what you expect", the top three levers, and the finance view
  (NPV and discounted ROI, the course's method) for those who want it.
- Every input says where it came from: "From your figures" (with the report and period), "Your estimate", or "Typical figure".
- End-to-end: milestones become tasks with due dates; monthly review sessions go on the calendar; "Start the plan" freezes a
  baseline; monthly check-ins record actual gains and costs and show ahead/behind; "Wrap up" records the final ROI and lessons.
- Compare plans: a ranked table with a weighted score (the course's weighted scoring), so the owner sees what to do first.
- Works without JavaScript (one form, server-calculated results); with it, live and drag-and-drop.

Non-goals (v1)
- No AI call in the builder. (The chat assistant sees each plan's headline numbers in its existing context list.)
- No tax, depreciation or accounting treatment; one-time purchases count as costs when paid.
- No multi-user collaboration, no export file.

Anti-goals (failure even if it works)
- A number that looks verified but is a guess. Guesses are always labelled; the owner's figures carry their source.
- Finance jargon in the main view. NPV and discount rate live in the "Finance view" details.
- A wall of fields. A block shows at most four inputs; anything more goes in its "More" area.

## 3. The blocks

Money blocks give a monthly gain (extra gross profit) or a monthly cost. Plan blocks give structure.

| Block | Inputs (defaults) | Monthly effect |
|---|---|---|
| Extra sales | orders a month, average sale, gross margin %, months to reach full speed | orders x sale x margin x ramp |
| New customers | new customers a month, average sale, visits a year, gross margin %, months a customer stays (12), months you win them (0 = whole plan) | active customers x visits/12 x sale x margin; active = customers won in the last "stays" months |
| Price change | monthly sales affected, price change %, change in orders % | sales x ((1+p)(1+v) - 1) - sales x (1-margin) x v (a loss counts as a cost) |
| New product or service | units a month, price, cost per unit, months to full speed | units x (price - unit cost) x ramp |
| Cost saving | saving a month, from month | saving |
| Time freed up | hours a week, value of an hour | hours x 52/12 x value |
| One-time cost | amount, month paid | amount in that month |
| Monthly cost | amount a month, from month, for how many months (0 = ongoing) | amount |
| New hire | hours a week, hourly pay, payroll extras % (35), from month | hours x 52/12 x pay x (1 + extras) |
| Marketing spend | amount a month, from month, for how many months | amount |
| Loan | amount, yearly interest %, years | cash in at month 1; payment each month; only the interest counts as a cost |
| Goal (one per plan) | what success looks like, by when | the plan's goal and target date |
| Scope | what's included, what's not (lines) | shown on the plan |
| Milestone | title, month | becomes a task due in that month |
| Risk | what could go wrong, how likely, how bad (low/medium/high), what you'll do | risk level; a high one points at the Cautious view |

Each block reads as a sentence with its numbers inside it ("Hire someone for [20] hours a week at [$20] an hour"); the numbers
are real inputs that can also be dragged sideways to scrub (explorable-explanation style), with arrow keys as the keyboard path.

Ramp: the effect grows in a straight line to full by the ramp month (min(1, month / ramp)). Months are counted from the plan's
start (month 1).

## 4. The calculation (one engine in Python, mirrored in JavaScript)

For month t = 1..H (H = 12, 24 or 36): gain_t, cost_t, net_t = gain_t - cost_t, cumulative, cash_t (net plus loan in, minus loan
principal), cumulative cash.
- Net gain = sum(net). ROI = net gain / total cost. Payback = the first month the cumulative net is >= 0 after being below 0
  ("from the first month" if it never goes below; "not within H months" if it never recovers).
- Cash needed = the lowest point of cumulative cash, as a positive amount.
- Still works at = total cost / total gain (the share of the expected gains needed to break even over H months). For linear gain
  blocks, the threshold of the key input (orders, units, saving, hours) with every other block as expected.
- Levers = each numeric input moved +-20 %, ranked by the change in net gain; the top three shown.
- Scenarios: Likely (as entered), Cautious (gains x 0.7, costs x 1.15, ramps x 1.5), Hopeful (gains x 1.2, ramps x 0.75).
- Finance view (course method): NPV = sum(net_t / (1 + r)^(t/12)), r = discount rate (default 10 %, the course's 5-15 % range);
  discounted ROI = (discounted gains - discounted costs) / discounted costs; discounted payback.
- Verdict: "Strong" (pays back within 12 months and ROI >= 100 %), "Pays off" (pays back within H and net gain > 0), "Stretch"
  (pays back within H but only in the last third, or cash needed is more than half the net gain), "Doesn't pay back in H months",
  or "Add a gain and a cost" when either side is empty.

Python (`gambit/workspace/plan_model.py`) is the truth for anything saved or shown without JavaScript; `static/plan_builder.js`
recalculates in the browser for live feedback. A parity test runs both on the same cases.

## 5. End-to-end flow (stages from the course's process groups)

1. **Start** (Initiating): `/work/plans/build` shows the kits with what each answers ("Should I hire help?"). Choosing one makes
   a draft plan and its model, prefilled from the owner's latest reports, and opens the builder.
2. **Plan** (Planning): the builder. Left: the plan's lanes (Why: goal and scope; Money in; Money out; How: milestones and
   risks), a block palette, live block chips ("+$1,240 a month"). Right, sticky: verdict, four headline numbers, the chart, the
   scenario switch, "still works at", levers, finance view. Autosaves.
3. **Do** (Executing): "Make tasks from milestones" (due dates from month numbers once started, idempotent), "Add monthly
   check-ins to the calendar" (one review session per month for the horizon, idempotent).
4. **Track** (Monitoring and controlling): "Start this plan" sets the start month, freezes a baseline copy (course: "a documented
   starting point used for future comparison") and marks the plan active. Monthly check-ins record actual gain and cost; the
   page shows planned vs actual cumulative, ahead/behind, and the ROI so far. Later edits are allowed; the baseline stays, and a
   change log records what changed after the start.
5. **Close** (Closing): "Wrap up" records whether the goal was met, what went well, what to improve, and the final ROI from the
   check-ins; the plan is marked completed.

Compare (`/work/plans/compare`): every plan with a model, ranked by a weighted score (course method): Return 30 %, Payback speed
25 %, Cash needed 20 %, Risk 15 %, Confidence 10 % (each 0-5 on a fixed scale shown on the page).

## 6. Storage

`workspace.db` goes from version 1 to 2 with one new table, `plan_models (plan_id PRIMARY KEY, owner_id, model TEXT JSON,
created_at, updated_at)`. Additive, in one `BEGIN IMMEDIATE`, version bumped inside it; a version-1 file is upgraded in place on
first open. Deleting a plan deletes its model; "Delete all my data" deletes them too. The model JSON holds blocks, settings
(horizon, scenario, discount rate, currency), the baseline, check-ins, change log and wrap-up. Owner-scoped like every other
Workspace table.

## 7. Routes (all private, CSRF + same origin on POST, `no-store`)

`GET /work/plans/build` (kits), `POST /work/plans/build` (create from kit, request key), `GET /work/plans/<pid>/build`,
`POST /work/plans/<pid>/build` (save whole model; JSON for the script, redirect for the form; also add / remove / move a block
without JavaScript), `POST .../build/start`, `.../build/checkin`, `.../build/tasks`, `.../build/reviews`, `.../build/close`,
`GET /work/plans/compare`. The Plans list shows each plan's verdict and payback; the plan page shows a summary card linking to
the builder; the chat assistant's context lists plan headline numbers.

## 8. From the course (how each idea is used)

Triple constraint -> the builder's Scope / Time / Cost strip (scope blocks, milestones' last month, total cost). Process groups ->
the five stages. Scope statement -> the Scope block (included / not included). WBS -> milestones -> tasks. Risk register -> Risk
blocks ranked by likelihood x impact. Baseline, variance, change control -> Start, check-ins, change log. NPV, ROI, payback ->
the finance view (monthly discounting, labelled). Weighted scoring -> Compare. Lessons learned -> Wrap-up. Use case narratives and
a level-0 DFD for this feature are in section 10.

## 9. Research (owner pain and defaults)

See section 11 (filled from the research summary): the decisions owners face most, why they don't plan, and the sourced typical
figures used as kit defaults.

## 10. Use cases and data flow

Use case: **Build a plan**. Primary actor: business owner. Trigger: owner wants to know whether a decision pays. Preconditions:
1. Signed in. Normal course: 1. Owner opens Plans and chooses Build a plan. 2. System shows kits. 3. Owner picks a kit. 4.
System creates a draft plan prefilled from the owner's reports and shows the builder. 5. Owner edits, adds or removes blocks.
6. System recalculates and saves. Postconditions: a draft plan with a model and results. Alternative: 3a. Owner picks Blank.
Exception: 4a. No reports saved: inputs use typical figures, labelled.

Use case: **Track a plan**. Trigger: a month has passed (temporal) or owner opens the plan. Preconditions: 1. Plan started.
Normal course: 1. Owner enters the month's actual gain and cost. 2. System compares with the baseline and shows ahead/behind and
ROI so far. Postconditions: the check-in is saved.

Level 0 data flow: Owner -> 1.0 Build plan -> D1 Plans, D2 Plan models; D3 Reports -> 1.0 (owner's figures); 2.0 Make it real
reads D1/D2, writes D4 Tasks, D5 Calendar; 3.0 Track reads D2 baseline, writes D2 check-ins; 4.0 Compare reads D2 -> Owner;
5.0 Close reads D2 check-ins, writes D1 status, D2 wrap-up.

## 11. Research summary (sources in the session's research notes)

Most common, most painful decisions (NFIB SBET Sep 2026; Fed SBCS 2025/2026): raising prices (net 31 % raised, 31 % plan to;
rising costs the top challenge for 75-77 %), hiring (labor quality the #1 problem, 26 %), cash flow and financing (56 % struggle
with operating costs; 60 % of online-lender users found the cost higher than expected), equipment (51 % made capital outlays),
marketing to grow sales (#1 operational challenge), cutting costs, expansion (rare, high stakes).

Why owners don't plan: gut feel (72 % of decisions in a UK SME survey), no forecast (23 % have no cash-forecasting tool), small
firms judge investments by payback rather than NPV (Danielson & Scott 2006), ~88 % of spreadsheets contain errors (Panko).
Planning tools (LivePlan, Upmetrics) are built for a one-off lender document, with every number typed by hand.

What makes ROI credible: payback in months first, the cash dip and its month, break-even volume, three cases, and "what would
have to be true" (Roger Martin). Defaults used (each labelled "Typical figure" with its source on the page):
- Payroll extras 35 % (wages are 74.1 % of compensation at 1-49-worker firms, BLS ECEC Jun 2026: about 1.35 x wages).
- Price change: +5 % price, -3.5 % orders (food-away-from-home elasticity about -0.7, Andreyeva et al. 2010); the page shows the
  break-even order loss dP / (margin + dP).
- Search ads: about $70 per lead (LocaliQ 2025 average); 30 % of leads buying is the builder's assumption, labelled as such.
- Equipment life: 5-9 years (IRS Pub 946), used only as the default horizon hint.
- Discount rate 10 % (course: typical 5-15 %).

Interaction: start from a kit prefilled with real numbers; numbers you can drag inside sentences; recalculation in the browser
under 0.1 s; plain verdict words (Strong / Pays off / Stretch / Doesn't pay back); compare options side by side; duplicate a
plan to try a variant.
