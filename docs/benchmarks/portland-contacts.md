# Portland contact discovery benchmark

The revised reader found candidate business email addresses for **61 of 300 businesses (20.3%)**, up from 47 (15.7%). It found a named person with a role at **24 businesses (8.0%)**, up from 10. Only **one** business had enough evidence to pair a staff role with an individual email. No purchasing authority or mailbox delivery was verified.

These are research suggestions from public sites. A result does not establish that a business wants proposals. The sample was used for tuning, so it is a regression benchmark. The next independent measurement needs a new sample.

## What changed

| Measure | Initial reader | Revised extraction on the same pages | Including larger pages |
| --- | ---: | ---: | ---: |
| Businesses with retrieved HTML | 127 | 127 | 135 |
| At least one email candidate | 47 | 57 | 61 |
| Named staff role | 10 | 20 | 24 |
| Direct name, role and email association | 0 | 1 | 1 |
| Phone | 58 | 100 | 107 |
| Inquiry form | 47 | 52 | 57 |
| Any email, phone or inquiry form | 84 | 103 | 110 |

For **18 businesses** the reader found both an email and a named role. Seventeen of those businesses have separate evidence for each, so the email cannot be attributed to the named person. Six more have a role without an address. Another channel was available for 49 businesses with no email candidate.

The reader now recognizes staff titles in adjacent headings, short biographies and signatures. A compact staff card can pair a person with an existing mail link only when the heading is unique, a single link is present and the published address supports the association. Other evidence includes explicit name and title lines or structured records. A match never verifies who makes buying decisions.

It distinguishes customer tools such as scheduling portals from instructions directing vendors to a portal. Held records stay held. It identifies additional business-specific metadata, checks the organization name and website before considering other-domain metadata and flags alternate domains for review. The phone fallback uses the existing business phone reader. Counts reflect the review panel, so phones already elsewhere in Leads can contribute to the increase.

[Category results](portland-contact-results.csv) count each business once per measure. A staff role can be a manager, partner or owner. Several contact channels can overlap. The addresses column counts individual suggestions, which can exceed the number of businesses. Each category has 15 observations, so a single business changes its rate by 6.7 percentage points.

The result includes **82 addresses**. Of those, 23 use a different domain. Eighteen businesses have only different-domain candidates. Restricting the result to at least one same-domain or subdomain address leaves **43/300 (14.3%)**. Different-domain suggestions need particular scrutiny. No addresses were generated from names.

The baseline includes false suggestions. Examples include order instructions interpreted as addresses and adjacent phone digits merged into a mailbox. Removing those addresses did not eliminate a business from the results because those sites had other candidates. There was no independent human review of every business. Precision, recall against all published addresses and deliverability remain unmeasured.

## Why the result falls short of 70%

| Final outcome | Businesses |
| --- | ---: |
| No website listed | 87 |
| Third-party platform only | 1 |
| Robots file unavailable | 29 |
| Access disallowed by robots rules | 6 |
| Redirect outside the approved site | 16 |
| DNS failure | 14 |
| HTTP error | 8 |
| Still above the page limit | 3 |
| Other network error | 1 |
| HTML retrieved, no email suggested | 74 |
| HTML retrieved, email suggested | 61 |
| **Total** | **300** |

The 135 sites with HTML include 15 with no readable content. The email rate among sites that returned HTML was 45.2%. The rate among all 213 listed websites was 28.6%. Reaching more than 70% of 300 would require 211 businesses. Even if every retrieved site supplied a suitable address, at least 76 more businesses would need another source.

The next priority is finding an official website for missing and outdated listings using a second public source, with business name and location checks. Keep third-party listings separate from contacts confirmed on an official site. Respect website exclusions and show uncertainty when the source is ambiguous.

## Method and limits

- Source material came from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) via the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API), with a data timestamp of 2026-12-20 00:36:05 UTC. The Portland-area bounding box was 45.40 to 45.65 latitude and -122.85 to -122.43 longitude. This is a single-market sample with equal category weights.
- The query returned 6,219 named map objects. Sampling used Python's random seed 155300, working from smaller category pools to larger ones and skipping duplicate normalized names or website hosts. A missing site remained in the sample. No outcome-based replacements were made. Some listings can be stale or refer to a chain.
- The sample SHA-256 was `7231575a664d75a9bc33f4b6ec6e3822efcdee23477dedcb9e3befd621457de2`. The same 300 businesses are counted at every stage. Commercial cleaning was the service used to prioritize staff roles.
- The initial pass ran the opt-in contact reader directly, with up to six page attempts per site, a 15-second fetch deadline, at most six concurrent sites and no logins. It retrieved 410 pages in 761 requests, including robots checks and redirects. Median time across 212 attempted websites was 1.48 seconds and the 95th percentile was 11.93 seconds.
- Only the 11 sites over the initial size limit received a separate larger-page trial. That trial allowed three page attempts of up to 2 MB each. It retrieved 18 pages in 36 requests. Eight sites became readable. Median time for those attempts was 1.63 seconds. The product allows the higher limit only on the homepage and reduces the remaining page count when that allowance is used.
- The revised results replayed the captured pages locally. They do not measure a second full crawl, changed link ordering, account-specific suppression, live search availability or end-to-end lead qualification. A successful homepage does not mean every page was available. Alternative contact channels count only evidence found on the captured sites.
- The benchmark used a separate local scratch directory. No customer database, paid APIs, proposal drafting, mail delivery or queue operations were used. The repository contains aggregate results only. The private capture should stay outside version control.
- To regenerate the aggregate results from the local snapshot, run `python scripts/replay_public_contacts.py ../public-eval docs/benchmarks/portland-contact-results.csv` from the contact-intelligence worktree. This replay makes no network requests.
