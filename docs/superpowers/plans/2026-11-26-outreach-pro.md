# Outreach Pro: implementation plan (2026-11-26)

Design: `docs/superpowers/specs/2026-11-26-outreach-pro-design.md` (owner approved). Branch `feat/outreach-pro`.
Overnight run: built by one session, rulings in this file (the stage ledger).

## Shape

The build is additive. A run takes the new path ("pro") when `RunDeps.researcher` is set (Claude, live mode). Without it
(demo, OpenAI, no AI) the run behaves exactly as today, so every existing test keeps its meaning.

| Part | Files | What |
|---|---|---|
| 1 Area | `outreach/area.py` (new), `qualify.py`, `sources.py`, `runs.py` | `RunArea`: run places geocoded once (ZIP point, city box centre), `miles(city, state, zip)` with a per run cache. `qualify(..., near=)` counts a place within 25 miles. Map search uses a 25 mile circle for ZIPs and cities. Each lead stores `distance` (miles and from which place). |
| 2 Trades | `sources.py`, `runs.py` | `TRADE_WORDS` for the trades kind (HVAC, plumbing, roofing, electrical) plus the user's own words; `search_query(trade=)`; the pro run asks one search per trade word before the widening rounds (at most 8 rounds). |
| 3 Brief | `outreach/brief.py` (new), `claude_client.research` | One Claude call with web search per lead that passed the first screen. Plain line answer (`WHAT`, `OWNER`, `RATING`, `HOURS`, `SIGNAL`, `PHONE`, `ADDRESS`, `EMAIL`, `FIT`). A line is kept only when its source is one of the call's citations and (for quotes, ratings, phones, emails, owner names) the value is in that citation's text. Stored in `details["brief"]`. |
| 4 Messages | `drafting.py`, `claude_client.write`, `checks.py`, store v4, routes | One write call returns subject, body, call opener and text. Every lead gets a draft row; a lead with no email gets "Add their email to send". Write it again with a one line instruction. Listing emails carry their source. |
| 5 Page | `work_outreach_run.html`, `ui.css` | Lead cards on `ui.css`, best first; summary line; skipped list folded; feed closed after the run. |
| 6 Google | `outreach/places.py` (new), `app.py` | Places API (New) Text Search with the standard library, only when `GAMBIT_GOOGLE_PLACES_KEY` is set; 30 requests a day in app (store table `places_usage`). |

Store: `outreach.db` v4 adds `drafts.call_opener`, `drafts.text_message`, `drafts.instruction` and table
`places_usage (day, owner_id, count)`. Additive, forward only, one transaction; v1, v2, v3 files upgrade.

## Tasks (TDD: a failing test first for each)

1. `area.py`: miles from a ZIP, from a city with a state, unknown place is None, cache, 25 mile edge. `qualify(near=)`:
   Palm Beach Gardens address for a 33418 run counts; a town 40 miles away is skipped; headquarters still never counts.
2. `sources.osm_candidates`: ZIP and city use a 25 mile circle. `search_query(trade=)`; `trade_words(inputs)`.
3. `brief.py`: `parse_brief(raw, org, own_domain)` keeps cited lines only; listing email accepted from a listing host when
   the cited text names the business; role inboxes refused; quotes verbatim; fit score 1 to 10; reasons from kept signals.
4. `claude_client.research` sends the brief prompt with web search (3 uses) and returns text plus citations (fake SDK).
5. `runs.execute` pro path: brief per lead, area by brief address, leads counted, every lead drafted (email or not),
   call opener and text saved, cost through the ledger (`outreach_brief`), cap respected, trade rounds.
6. Store v4 migration from v3; draft messages round trip; `set_recipient`.
7. Routes: `work_outreach_recipient` (typed address checked: format, role rules, suppression, already contacted, unique),
   `work_outreach_rewrite` (instruction, paid, checks). Both in `ENDPOINTS`, CSRF, owner 404.
8. Copy checks: 60 to 110 words when the packet carries a brief; "signal" demand may name the cited need; send checks
   accept a cited listing email or a typed one (recorded in details).
9. Page: cards sorted by fit, summary line, tabs Email / Call opener / Text with Copy, skipped fold, feed closed.
10. `places.py` with a fake opener; daily limit; off without the key; candidates carry rating and reviews.
11. Notes: `01 Architecture Rules.md` exceptions (25 miles, listing emails, dormant Google host).

## Draft quality bar (three samples from fixture briefs; the prompt is held to these)

Rules: one specific opener from the brief, one proof point (an approved sender fact), one small ask, 60 to 110 words, no
dashes, nothing a template would say.

**Brief A** (roofer, Yelp quote "Called three times and never got a call back", closes 5 pm, sender fact "We answer every
call for 14 roofing companies in Palm Beach County"):

> Subject: The calls Altec Roofing misses after 5
>
> Mike, one of your Yelp reviewers wrote that they called three times and never got a call back. Your site says the office
> closes at 5 pm, which is when most homeowners finally have time to call about a leak. We answer every call for 14 roofing
> companies in Palm Beach County, book the inspection on your calendar and text you the details. Nobody calling you would
> know it was not your front desk. Would a 15 minute call next Tuesday be worth it to see how it would work for Altec?

**Brief B** (HVAC, no online booking, 4.8 stars from 96 Google reviews, sender fact "Set up in one week"):

> Subject: Booking for Coastal Air customers
>
> Coastal Air has a 4.8 rating from 96 Google reviews, so people clearly like the work. Right now the only way to book a
> visit is to call during office hours. We add an AI receptionist that answers every call, day or night, and books the
> visit straight into your schedule, and it is set up in one week. Your techs keep working while the phone gets answered.
> Would you be open to a short call next week to see it with your own numbers?

**Brief C** (plumber, no website, listed on BBB since 2009, sender fact "Our clients get a website that books jobs"):

> Subject: A website for Jupiter Plumbing
>
> I found Jupiter Plumbing on the BBB, where you have been listed since 2009, but I could not find a website for you.
> People who search for a plumber at night usually call whoever shows up with a way to book. Our clients get a website
> that books jobs and answers questions, and calls that come in after hours get a text back right away. I would be glad
> to show you what yours could look like. Would a short call this week work for you?

## Rulings (owner asleep; each call made for the goal)

- Ruling: the pro path runs only when Claude is the outreach provider and the server is live (not demo); demo and OpenAI
  keep today's path. Why: no rebuild of a working path; the owner's server runs Claude.
- Ruling: the brief replaces the separate fit check and the phone and address lookup on the pro path (one paid call per
  lead instead of up to two). Why: cost per lead stays inside $0.30 with room for the draft.
- Ruling: Claude's search is told "within 25 miles of" the run places instead of a list of towns. Why: listing the towns
  needs a reverse geocoding service Solwise does not have; the area check by distance still decides.
- Ruling: a city run place is the centre of the geocoder's box for that city; a business place is its ZIP when the
  address has one, else "City, ST". A place the geocoder cannot find is out of area unless it is a run place by name.
- Ruling: the fit score shown is Claude's 1 to 10 judgement, and the two reasons shown under it are the two strongest kept
  signals (each with its source), never Claude's own free text. Why: evidence or nothing.
- Ruling: a listing email keeps `email_status = 'published'` (the column's check allows nothing else) and its source is
  recorded in `details["email_from"]`; the card says "from Yelp" (or the listing's host) before Accept.
- Ruling: an address the user types is recorded as `details["email_from"] = {"how": "typed"}`; send checks accept it.
- Ruling: Write it again is synchronous on the press (one paid call), like Approve and draft today.
- Ruling: Google Places is called once per trade word per run place, up to 20 results, with the field mask for phone,
  website, rating, review count, hours and the maps link; reviews are not requested (their text is the brief's job).
  Why: fewer billable fields; the brief already cites reviews.
- Ruling: the lead card page shows only for runs whose leads were researched (have a brief); earlier runs keep their
  page (review I6). A pro run still shows the classic page until its first brief lands; the live feed reloads at the end.
- Ruling: classic (non Claude) runs keep the 5 mile ZIP circle and the city box; only Claude runs search 25 miles (I6).

## Review (one independent review, Opus) and fix pass

1 Critical, 6 Important, 7 Minor, all fixed with a failing test first (`tests/test_outreach_pro_review.py`, the
review block at the end of `tests/test_outreach_pro_web.py`):
C1 a business that refuses email or wants its portal never gets a listing email (`Decision.no_email`); I2 Edit keeps
the call opener and text so a pro draft can be accepted; I3 number, quantity and phrase checks cover the opener and the
text; I4 WHAT must mostly match its cited text and the reason shown is the cited quote; I5 numbers match whole numbers
only, SINCE needs a since or founded word; I6 template and radius as above; I7 every brief address is tried before a
far one skips the lead (and a citation may name the business more than once); M8 an address can be added only to a
lead; M9 Write it again needs the Claude writer; M10 Google keeps the map's problem lines; M11 one failed Google request
keeps the rest; M12 signals reach the writer once; M13 the owner's name is protected from dash repair; M14 since and
hours show their sources. Deferred: the Places daily counter is not atomic across two runs at once (one owner has at
most one run at a time, so it cannot happen today); Copy copies the body without the footer (the footer is added at Send).
