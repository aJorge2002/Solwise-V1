# Stage 4: leads that work like a pipeline (2026-11-27)

Source: `docs/handoff/2026-11-27-overnight-everything.md`, Stage 4. Built inline, test first, one review.

## Data (outreach.db v6, additive)
- `prospects.stage TEXT NOT NULL DEFAULT ''`: the stage the member chose; '' means "work it out".
- `runs.again_of INTEGER NOT NULL DEFAULT 0`: a Run again search remembers the search it repeats.
- Stage of a lead (`gambit.outreach.pipeline.stage_of`): the chosen stage, else Won when it became a client, Emailed
  when its email was sent, Not a fit when its email was rejected, else New.
- Stages: New, Emailed, Replied, Call booked, Won, Not a fit.

## Pages (the lead card page, `work_outreach_run_pro.html`)
- One toolbar inside the leads list (a `ui-list`, so the list and its tools are one main choice): List or Board
  (`?view=board`), the counts by stage, Run again, the bulk form and the Keyboard help line.
- Board: six columns, each lead a row with a Move form (stage select and Move). Board is never the default.
- List: a Pick checkbox per card (`form="or-bulk"`); Accept, Reject or Write them again (one instruction) for the
  ticked leads. Same rules as one at a time; Write them again at most 10 per press (each is one paid call).
- Each card shows its stage and a closed "Move to" disclosure with the same Move form.
- Keyboard (outreach.js): j and k move, a accepts, r rejects, e opens the email; ignored while typing.

## Endpoints (join `ENDPOINTS`)
- `work_outreach_stage` POST `/work/outreach/prospects/<id>/stage` (stage, view).
- `work_outreach_bulk` POST `/work/outreach/runs/<id>/bulk` (op accept, reject or rewrite; draft ids; instruction).
- `work_outreach_again` POST `/work/outreach/runs/<id>/again`: same inputs, the lead check and one running search
  rule as a new search; the runner skips every business this member found in earlier searches.
- Past searches on Leads get Run again beside Delete. Agency tiers: all three are the "leads" feature.

## Done when
Stage moves, bulk actions and Run again are tested; existing lead tests stay green; the lead page has 5 or fewer
main choices with held, skipped and the feed showing.
