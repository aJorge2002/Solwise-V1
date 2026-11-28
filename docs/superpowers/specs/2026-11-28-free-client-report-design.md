# Free client report (the brief), 2026-11-28

## Intent
The owner: the brief must sit high on the home page, lead with Solwise's most valuable and lucrative parts, quietly win the
visitor over to sign up, and give a result that is accurate and genuinely useful. Chosen (owner): a real lead preview, with
some details blacked out on purpose and an "unlock the full report" step at sign up. The owner handed over the how.

## What the visitor does
1. On `/`, right under the headline, a three field form: what you sell, where (a city or ZIP code), who you want as clients.
   One button: "Get my free client report". The hero's main button points at it.
2. POST `/report` checks the form, the limits and the cache, then looks at real local businesses (see Engine). A progress
   page names what is being checked while it runs (polls a small status read; works without scripts by refreshing).
3. `/report` shows the report:
   - A headline with real counts: "We checked 12 contractors near Fresno. 9 have gaps you can fix."
   - Four tiles of real counts (no website, no online booking, no chat after hours, no way in but a phone call, and so on),
     each tied to the Solwise feature that sells or delivers the fix.
   - The top three leads: what each is missing, in clear, with where it was seen; what to offer them. Their name, website,
     phone and address are blacked out. The first email, call opener and text are shown as locked.
   - The rest of the leads as blacked out rows (no data in the page), then what unlocks: names and contact details, the
     words to win each one, follow ups, a pipeline from New to Won.
   - "After they say yes": Answer (AI receptionist, missed call text back, chat, AI replies), Book (booking pages, forms,
     calendar), Bill (invoices, monthly retainers, rebilled usage), Prove (monthly results report, client phone app, your
     brand). Every line true in the code.
   - "Unlock the full report": a free account (signup with `next=/report`). Nothing is sent to the businesses.
4. Signed in, the same report shows everything, with sources, plus "Find more and write the emails", which opens Leads
   with the same where, service and kind filled in.

## Engine (accuracy)
- Candidates: the Leads source (OpenStreetMap through `outreach.sources`, fixtures in demo mode). No paid AI, no Google.
- Each business's own homepage plus at most one linked page, read with the safe fetcher (robots, public addresses only).
- Gaps: `outreach.needs` only (deterministic, evidence based); `fits` from the visitor's service.
- Bounds: up to 14 businesses with a website read (4 at a time), up to 6 without one, 30 s for the whole report.
- Counts are only what was checked. A short note says how: checked automatically from their own pages today; a booking or
  chat tool we do not recognise may be missed.

## Limits and data
- POST only starts network use. Per network address 4 reports an hour (memory), per server `GAMBIT_REPORT_DAILY`
  (default 150) a day, at most 3 running at once; the same place and kind within 24 h reuse the saved result.
- `reports.db` (beside the other databases): the report row (token hash, owner once claimed, inputs, status, result) and
  the 24 h market cache. Cookie `solwise_report` (HttpOnly, 7 days). Claimed on the first signed in view. Rows older
  than 30 days are swept.
- The blacked out parts are never sent to a signed out browser.

## Approaches considered
- Real lead preview (chosen by the owner): real, checkable value; costs public lookups for anonymous visitors.
- Rework the AI quiz prompt: cheap, but can only reflect back what the visitor typed.
- A written section: no per visitor value.

## Left as is
The owner quiz at `/get-started` (the small business brief) stays, linked from the owners' section lower on the page.
