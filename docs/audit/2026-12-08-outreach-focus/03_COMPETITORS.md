# 03 — Competitors for the chosen job (accessed 2026-12-08)

Job: *a freelancer or small agency selling digital services to local service businesses wants a short list of local
businesses that need the service, with proof of the need, a way to reach them, and a message to send.*

Method: live web research. Official product and pricing pages first; Trustpilot and third-party reviews only for
complaints (marked **anecdotal**). Many third-party pages are written by competing vendors (marked **biased**). G2,
Capterra, explee.com, the D7 pricing page and Get Map Leads blocked automated access: those figures are **[3P]**. No
product was bought or trialled, so **no competitor output was tested on the same inputs** as Solwise.

| Tool | Finds local SMBs | Detects need (site / reviews) | Contacts | Writes outreach | Sends | Entry price | ~200 qualified leads/mo |
|---|---|---|---|---|---|---|---|
| **LeadSwift** (closest) | Google Maps, Yelp | "SEO score", "website issues" filter (checks not itemized) | Owner + generic emails | Tokens, spintax, "AI" | Yes, unlimited senders, inbox | $24.99/mo, 1 search/day (official) | $49.99–$99.99/mo; leads unlimited |
| **D7 Lead Finder** | Up to 1,200 per search | Shallow flags: mobile, GA, schema, pixels | Emails, socials | No | No | ~$44.99/mo [3P] | ~$45–120/mo + a sender [3P] |
| **Scrap.io** | City → country extraction | Tech/pixel/meta only on top tier; no quality audit | Phone, emails, socials | No | No | $59/mo, 10k exports (official) | $59/mo; qualifying is manual |
| **Outscraper** | Google Maps API | No | Emails + verifier | No | No | 500 free, then $3 / 1,000 (official) | Often < $10/mo data; work is the cost |
| **Get Map Leads / Map Leads** | Maps | "AI website audit", 6 dimensions [3P] | Unverified | Unverified | Unverified | $59–449/mo [3P] | Unverified — check by hand |
| **Apify audit actors** (e.g. LatentLark) | Needs a Maps scraper | Detailed site checks, 0–100 score (official) | MX-checked emails, phones | Template opener | No | ~$0.004 per business | A few dollars; technical setup |
| **Explee** | Not local-SMB focused | No site-need audit shown | Emails | One AI email per prospect | Yes, pooled inboxes | ~$0.03/email [3P, biased] | Unclear |
| **Clay** | Not a native source | Build it with Claygent | Via credits | AI columns | Sequencer (Flex+) | $50/mo Flex (official) | $50–185/mo + building time |
| **Substitute: Google Maps + sheet + ChatGPT** | By hand | By eye | By hand | ChatGPT | Gmail | ~$0–20/mo | Low cash, ~10–20 h/mo (inferred) |

Notes: Apollo was reviewed and excluded as a poor fit for owner-operated local businesses (inferred; prices did not
render). Explee's complaints (n = 6, anecdotal): sending without approval, wrong offers, false "hot lead" tags.

## What customers already expect (table stakes)

* Category + city/ZIP search over Google Maps with phone, website, at least one email, rating and review count; CSV or CRM export.
* Filters for no website, low rating, few reviews.
* Results in minutes, not tens of minutes.
* $25–60/mo entry price; raw data costs $1–3 per 1,000 rows.
* Increasingly, built-in sending.

## Where competitors set a standard Solwise should not chase now

Volume and coverage (country-wide pulls, 10k–100k rows), data cost per row, sending infrastructure (rotation, warm
pools, unified inbox), B2B contact databases. Solwise's map is western-US only and its research costs cents per lead.

## Verified weaknesses (cited) vs suspected opportunity

* **Verified:** data tools give rows, not reasons (Outscraper, Scrap.io: no audit; D7: shallow flags; LeadSwift's checks
  not itemized). Contact accuracy complaints (anecdotal). Approval-free automation caused harm (Explee, anecdotal).
* **Suspected opportunity (not proven):** *a short list of local businesses, each with a quoted, sourced reason it needs
  this specific offer, and an approval-first email + call opener + text.* No competitor page found combines a cited,
  quoted reason with human-approved multi-channel drafts. Review-text pain ("never answers the phone") for answering
  and review offers is not mentioned by any competitor page found.
* **Risk:** site checks themselves are commoditised (~$0.004 per business). The defensible part can only be the
  accuracy of the reasons and the message. Solwise is priced above LeadSwift ($49 vs $25), so it must win on time saved
  per *qualified* lead, not on rows.

Sources: leadswift.com/pricing; d7leadfinder.com; scrap.io/pricing; outscraper.com/pricing; clay.com/pricing;
mapleads.io; apify.com/latentlark/local-lead-audit; trustpilot.com/review/{leadswift.com, scrap.io, outscraper.com};
prospeo.io/s/leadswift-pros-and-cons; salesforge.ai/blog/explee-review; snov.io/blog/d7-lead-finder-alternatives;
softwareadvice.com/product/547042-Get-Map-Leads (all accessed 2026-12-08).
