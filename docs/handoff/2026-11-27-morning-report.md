# Morning report: the overnight build (2026-11-26, about 01:45 to 05:00 Pacific)

Five of seven stages are live on solwise.org; Stage 6 (the evaluation) is written; Stage 7 is next (the run stopped at
84% of the 5 hour usage window, as the prompt asked). Continue with `docs/handoff/2026-11-27-overnight-continue.md`.

## What shipped

| Stage | PR | Merge | Backup taken first | Health after deploy | Review |
|---|---|---|---|---|---|
| 1 Outreach Pro | aJorge2002/Solwise-V1#9 | `1d66cd3` | `solwise-backup-20261126T112200Z.tar.gz` | healthy, all checks pass, outreach.db v4 | 1 Critical, 6 Important, 7 Minor: all fixed |
| 2 UI phase 3f | aJorge2002/Solwise-V1#11 | `af297c1` | `solwise-backup-20261126T115315Z.tar.gz` | healthy | 3 Important, 7 Minor: all fixed |
| 3 Phone app (phase 4) | aJorge2002/Solwise-V1#12 | `63120fd` | `solwise-backup-20261126T120915Z.tar.gz` | healthy | 3 Important, 5 Minor: all fixed |
| 4 One product | aJorge2002/Solwise-V1#13 | `2d44b49` | `solwise-backup-20261126T122954Z.tar.gz` | healthy | 5 Important, 6 Minor: all but one Minor fixed |
| 5 Agents section | aJorge2002/Solwise-V1#14 | `acf9538` | `solwise-backup-20261126T124740Z.tar.gz` | healthy | 1 Important, 9 Minor: Important and 4 Minor fixed |
| 6 Value evaluation | docs PR | | no deploy | | |
| 7 Value lift | not started | | | | |

Every health check: `docker compose ps` healthy; inside the container `/healthz`, `/`, `/login`, `/signup` 200 and
`/agency`, `/app`, `/work/outreach` 302; `https://solwise.org/healthz` 200; no error, exception or traceback in the
logs since the restart. Full suite before each release: 6798, 6891, 6911, 6918, 6932 passed (1 skipped each).
Old files removed from the server's code folder because tar does not delete: `static/agency.css`,
`static/phone_app.css`.

## What was not checked

- Nothing was tried signed in (I cannot sign in for you): no live Outreach run, no Won, no phone app approval, no
  Agents page with real data, nothing on a real phone. The pages were checked through tests only.
- No live Claude, Google or Gmail call was made. The cost per lead of the research brief is estimated at 5 to 15 cents
  from the design, not measured.
- Dark mode and the print view of the results report were not looked at.

## Try first while signed in

1. **Leads** (top bar) > Find clients: "AI receptionist and front office setup for home service trades", Contractors
   and trades, `33418`, 10 leads. Expect lead cards best first, each with a cited brief, the distance from 33418, an
   email (or "Add their email to send"), a call opener and a text. Look at the cost line at the top.
2. On a lead you like: **Won, make them a client** > Yes, make the client. You land on the new client's Home.
3. **Agents** (top bar, when AI agents and messaging are on): make one agent for two businesses; check Okay to send.
4. On a phone: sign in as a business owner login at `/app`: Home, Messages, Jobs.

## Rulings, by stage (every call I made for you)

### Stage 1 Outreach Pro (plan `docs/superpowers/plans/2026-11-26-outreach-pro.md`)
- The new path runs only when Claude is the provider and the server is live; demo and OpenAI keep the old path.
- The brief replaces the separate fit check and the phone and address lookup (one paid call per lead).
- Claude's search is told "within 25 miles of" the places (no town list: that needs a reverse geocoder).
- A city place is the centre of its geocoder box; a business place is its ZIP, else "City, ST".
- The fit score is Claude's; the two reasons under it are the two strongest cited signals, never Claude's own words.
- A listing email keeps `email_status = 'published'`; its source is in `details.email_from`; the card says "from Yelp".
- A typed address is recorded as `email_from = typed`; Write it again is synchronous on the press.
- Google Places: one request per trade word per place, no review text requested (the brief cites reviews).
- The lead card page shows for runs with briefs (and running Claude runs); older runs keep their page.
- Classic (non Claude) runs keep 5 miles and the city box.

### Stage 2 UI phase 3f (plan `docs/superpowers/plans/2026-11-26-ui-revamp-phase3f.md`)
- Tables became rows and number tiles; one sentence with a dash dropped ("Re-billing clients comes later").
- Long secondary forms fold behind one disclosure so each page keeps at most 5 main choices; repeated items are rows.
- Account template Delete uses the confirm step (no inline script).
- Frame classes renamed `ui-main` and `ui-main-body`; the agency frame loads only gambit.css and ui.css.
- `not_available.html` keeps its own small style block (standalone page; phase 5 restyles it).
- R20: one old test's markup words changed (`test_phase2_activity_names_members_and_filters`).

### Stage 3 Phone app (plan `docs/superpowers/plans/2026-11-26-ui-revamp-phase4.md`)
- R20: `tests/test_crm_access.py` `CLIENT_ALLOWED` gains `draft.decide` (the one named permission test change).
- The app loads only ui.css; the brand accent is `--ui-brand` with readable words picked from it.
- Home's Today is today's jobs in the business's zone; "It goes out at" uses the customer's zone (area code).
- A double tap says "This one was already sent or skipped." instead of an error page.

### Stage 4 One product (design `docs/superpowers/specs/2026-11-26-one-product-design.md`)
- Picked: one frame for the agency journey (Today, Leads, Agents, More), Outreach inside it; the financial workspace
  pages keep their frame for now.
- Won starts the client in the `free_week` phase; reuses the agency's client of the same name; a shared inbox
  (office@, info@) gets no person's name, the owner's name stays in the note with its source.
- The "Explore results" half of the Won step is not built (Explore holds no leads with cited contacts).
- Deferred: a user who is a client login in the selected agency and staff in another sees Leads without the frame.

### Stage 5 Agents (design `docs/superpowers/specs/2026-11-26-agents-hub-design.md`)
- Picked: a hub over the existing per business agents (no new table, no new sending path).
- Agents shows in the top bar without a client, while AI agents and messaging are on.
- Cost is monthly (usage is recorded by month) and shown only to members who see usage.
- Deferred Minors: per business reads (slow for hundreds of businesses), the agent page lists no drafts itself, the
  template description matched by name, many primary Send buttons with many drafts, more staff tests.

## What is left

1. Stage 7 (value lift): `docs/handoff/2026-11-27-overnight-continue.md`.
2. Your keys and accounts (not touched tonight, by the rules): Google Places key (switches on listings), Twilio paid
   account and A2P registration (texting, missed call text back, the AI receptionist), the $1 Stripe check.
3. The deferred Minors above, and the phase 5 public pages restyle.
4. Calendar OAuth settings are still not added (the `ce44efe` line in `CLAUDE.md`).

## Added in the morning (owner: "1-4 end-to-end")

Value lift released (PR aJorge2002/Solwise-V1#16, merge `01d29f1`, backup `solwise-backup-20261126T185803Z.tar.gz`,
healthy). Design and rulings: `docs/superpowers/specs/2026-11-26-value-lift-design.md`. Review 4 Important, 4 Minor,
all fixed. Try: a researched lead's email ends with "What we found about ..." (open the link); Won with a monthly price
(then Money shows the pay link); a client's Results page leads with "What Solwise did"; Bring in a list with a
GoHighLevel contacts export.

