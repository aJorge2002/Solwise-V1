# The brief questionnaire sells, and reads the owner's website (2026-11-10)

## Intent
The free-brief questions (`/get-started`) ask and give nothing back until the end. The owner wants them to sell the
way a consumer onboarding does (small promotions between questions) and to take the owner's website so the brief can
use it. Solwise is in beta, so every promotion must be true: no invented counts, testimonials or press.

## Goals
- Between questions, show what the owner is about to get, built from what they just said.
- Take a website address (optional), read it the way Research does (homepage + up to 2 pages, same safety rules), show
  the owner what was read at once, and let the brief quote it.
- Keep every screen a plain form; keep answers off URLs; keep the AI cost at one call per brief.

## Non-goals / anti-goals
- No made-up numbers, user counts, logos or testimonials. No "12,000 builders".
- No extra AI call for the website: the excerpt rides in the brief prompt.
- No change to the drafts.db schema.

## Screens (five questions, two reward screens)
1. `q/1` Business type (unchanged).
   -> **Peek** `/get-started/peek`: "Here's the kind of brief you'll get": the fictional example brief that matches the
   business type (service / retail / prelaunch; others show service), its headline, hypothesis and first action,
   labelled fictional, "Yours is built from your answers." Continue -> q/2.
2. `q/2` **Website**: "Got a website? Drop it in." One text box (`website_url`, 200 chars, bare host allowed, https
   assumed) or the tick "No website yet". Submitting a URL reads the site on the spot (budget 8 s, at most 3 reads per
   draft, the hourly per-address cap), then
   -> **Site** `/get-started/site`: read: "We read N pages of host" + the page topics + one short quote from the
   homepage (<= 200 chars, personal data redacted). Not read: "We couldn't read host: reason. Your brief still works."
   None: "No worries. Your brief uses what you tell us; add a site later from Edit answers." Continue -> q/3.
3. `q/3` Goal, 4. `q/4` follow-up, 5. `q/5` records (unchanged, renumbered).
Every question screen carries one trust line: "Free. No card. Nothing is sent to the AI until you ask for your brief."

## The website in the brief
`answers["website"] = {"url", "host", "status": read|failed|none, "reason", "pages": [{"topic","url"}], "excerpt"}`
(excerpt <= 1,500 chars of the homepage text, redacted, for the model). `model_input` adds `website` (host, page
topics, excerpt); `ANSWER_IDS` gains `website`; the model may cite it and must only repeat words the excerpt holds.
The brief page gets a "From your website" section listing the pages read and the quote (made by the app, not the
model). The basic brief adds one fact from the site when it was read. A changed website clears the brief.

## Builder's calls
- `SiteFetcher.limit_total(seconds)` tightens one fetcher's deadline so onboarding stays quick.
- Reads are counted in the draft's answers (`_site_reads`), not a new column.
- Privacy page: one sentence on website reading (what is fetched, that the excerpt goes to Groq with the brief).
