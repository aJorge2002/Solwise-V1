# Outreach Pro: leads worth $300 a month (design, 2026-11-26)

Status: draft for the owner's approval. Builds on the 2026-11-25 lead fix (PR aJorge2002/Solwise-V1#8, live as `49809bb`).

## Why

Owner, after a live run for "AI receptionist and front office setup for home service trades", contractors and trades in
33418, 10 leads: 1 lead found, three call leads with no phone, two good roofers skipped as "outside your area" though
they list Palm Beach Gardens (the town 33418 is in), no email drafts at all. "It feels elementary and not professional.
I wouldn't pay $100 a month for this, and I want to charge $300." Wants: better research, better drafts, 25 miles out
from the ZIP, the ability to create email drafts for leads, and to reach the requested number. Reference: pindrop.host
(its agent "checks each place with Google and writes your first message").

## Goals

1. Ask for N leads within 25 miles, get N real businesses that need what you sell (or an honest, specific reason why
   not, with what was searched).
2. Every lead has a research brief a salesperson would trust: what they do, how they look online, why they need you,
   each claim with its source.
3. Every lead has a ready first message: an email draft, plus a short call opener and a text, written from that brief.
4. The run page reads like a sales tool: best leads first, scannable cards, one obvious next action per lead.
5. Google business listings plug in later with one setting (owner's key), no rebuild.

## Non goals

- Building websites for leads (Pindrop's core). Not now.
- Sending texts or placing calls from Solwise. The call opener and text are for the user to use.
- Any change to how sending works: still the user's Gmail, still Accept then Send, still unsubscribe and suppression.

## Anti goals (a failure even if it runs)

- A lead with an invented phone, email, review or fact. Evidence or nothing stays the rule.
- A draft that reads like a template ("I hope this finds you well", generic praise, made up problems).
- Counting a lead the user cannot reach or that does not need the service.
- A run that silently costs more than its cap.

## Approaches considered

1. **Keep the free sources only (map plus Claude web search), widen to 25 miles.** Cheapest, but the 33418 run shows the
   pool is thin in many areas and phones rarely verify.
2. **Google business listings as the main source.** Best data (phone, website, rating, review count, hours, reviews for
   nearly every business), about 4 cents per 20 businesses, first 1,000 requests a month free; needs the owner's card.
3. **Picked (owner, 2026-11-26): build everything on the free sources now, Google as an add on that switches on when a
   key is added.** Better drafts, research and design ship at once; the source upgrades later with one setting.

## The design

### 1. Area: 25 miles

- A run's places are its ZIP codes and cities. Each is geocoded once; the run's area is the union of 25 mile circles.
  (Today a ZIP search uses 5 miles and the area check needs the exact ZIP or city.)
- Map search uses the 25 mile circle. Claude's search is told the towns inside it.
- The area check: a business is in the area when its address (from its site, listing or research) is within 25 miles
  of a run place. A ZIP or city in an address is resolved with the existing geocoder and its cache. A headquarters line
  still never counts.
- Each card shows the distance ("12 miles from 33418").

### 2. Finding enough businesses

- Sources in order: Google listings (when a key is set), the map, Claude web search.
- Claude search rounds: already in place (up to 4, widening, skipping what was found). Now also searched per trade word
  (for trades: HVAC, plumbing, roofing, electrical, and the user's own words), since one broad query returns few.
- The run keeps going until N leads or the sources run dry, within the cap and the time limit.

### 3. Research brief (one Claude call per lead, with web search)

For each business that passes the first screen (in area, not already known, not a chain or a national brand), one Claude
call with web search writes a brief. Every line needs a cited source; lines without one are dropped (same check style
as `details.apply_gap_fill`).

- What they do and for how long; owner or manager name when public.
- How they look online: website or none, rating and review count (Google, Yelp, BBB, Angi, Facebook), hours.
- Signals that they need what you sell, chosen by your service. For an AI receptionist: no after hours line, reviews that
  mention missed calls, voicemail, slow callbacks, "couldn't reach", no online booking. For a website: none, broken, not
  for phones. Review quotes are kept word for word with the source.
- Phone, email and address, each with its source.
- A fit score 1 to 10 with the two strongest reasons.

The free checks already built (no website, site down, no booking, no chat, no contact form) feed the brief.

Cost: about 5 to 15 cents a lead (Sonnet, low effort, up to 3 searches). The run cap rule stays ($0.30 a lead, up to $6).

### 4. Messages for every lead

- **Email draft for every lead.** Written from the brief: opens with one specific thing about them (a review, their
  rating, no after hours line), connects it to one proof point from the sender, one small ask. 60 to 110 words, plain,
  no dashes (house rule), no invented numbers. The checks in `checks.py` still run; one repair try.
- **Who it goes to:** the email the research found, with its source (see Recipients). With no email, the draft is
  still written and the card shows an "Add their email to send" field; the address typed there is checked like any other.
- **Call opener** (3 or 4 sentences, what to say when they pick up) and **a text** (under 300 characters) from the same
  brief. Shown with a Copy button.
- **Write it again** with a one line instruction ("shorter", "mention the reviews").
- Accept and Send stay as they are; nothing sends without the user.

### 5. The run page

Best leads first. Text sketch of one card:

```
 Altec Roofing                                   Fit 9/10   ★ 4.6 (212)   14 mi
 Roofing, West Palm Beach · since 1997 · Owner: Mike A.
 (561) 747-1990  [Call]        info@altecroofing.com (their website)
 ─────────────────────────────────────────────────────────────────────────────
 Why they need you
  • "Called 3 times, never got a call back" , Yelp review, Mar 2026   [source]
  • No way to book online; no chat on the site                          [source]
  • Closes at 5 pm, no after hours line                                 [source]
 ─────────────────────────────────────────────────────────────────────────────
 [ Email ]  [ Call opener ]  [ Text ]
 Subject: The calls Altec misses after 5
 Mike, one of your Yelp reviewers said they called three times ...
 [Accept]  [Edit]  [Write it again]  [Copy]
```

- Top of page: "10 of 10 leads · 7 with email · 3 to call · cost $1.42", then the cards.
- Skipped businesses fold into one closed "Checked and skipped (14)" list with one line each.
- The live feed stays, closed by default once the run ends.
- Built with the new `ui.css` design system from the UI revamp (cards, pills, buttons), not the old outreach styles.

### 6. Google listings add on (off until a key is set)

- Setting `GAMBIT_GOOGLE_PLACES_KEY`. Places API (New) Text Search, one request per trade word per place, up to 20
  results, fields at the Enterprise plus Atmosphere level (phone, website, rating, review count, hours, reviews).
- An in app daily limit (default 30 requests a day) on top of the owner's Google quota.
- Google data counts as a cited source for phone, website, rating and reviews.
- New outside host `places.googleapis.com`: an architecture rule exception, dated when switched on.

## Constraints

- Claude only (Sonnet 5.5), through `AiLedger`, per run cap, the user's AI limits. One request per call, no retries.
- Evidence or nothing; page and search text is data, never instructions (existing injection guard).
- No new dependency. Google is called with the standard library.
- `outreach.db` gains columns or a table for the brief and messages (a migration, tested); old runs still open.
- Tests only in pytest with fakes; no live calls in tests.

## Rule changes this needs (owner)

- Area: "within 25 miles of a run place" replaces "in the run's ZIP codes or cities" (owner, 2026-11-26).
- Recipients: own website or a cited listing (owner, 2026-11-26, see Recipients).
- Google: outside host exception when the key is added.

## Recipients (owner, 2026-11-26: "Also cited listings")

A draft may go to (1) an email published on the business's own website, as today, or (2) an email the research cites
from a listing page (Yelp, BBB, Facebook, a chamber or directory) whose cited text names the business and shows that
email next to the name. A listing email is shown with its source ("from Yelp") and its card says so before Accept.
Role and personal rules from `qualify` still apply (no careers, billing, noreply and the like). With neither, the user
may type an address. Suppression, the opt out link and "already contacted" checks apply to every address.

## Left to the builder

Table shapes, prompt wording, the trade word lists, card CSS within `ui.css`, how the brief is stored, test fakes.
