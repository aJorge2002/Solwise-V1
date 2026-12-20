# Contact discovery in Leads

The search checks pages it already read when a business has no selected address. A separate **Find contacts** panel on a lead or a held business can read up to six pages, with a 15 second network budget. It uses the saved site, the existing site reader and its robots and redirect rules. A blocked page counts against the attempt limit. The network budget does not cover rendering or local processing.

Suggestions show their source, how the address was published, and a reason for the order. The first result may be a role without an email. General inboxes and staff names can appear separately. A person listed as a manager may be worth asking who handles purchasing. Their title alone does not establish that they approve purchases.

A lookup updates only the owner's stored research. It does not select an address, change the lead's status, update a draft, check mailbox delivery, submit a form or contact anyone. The existing ready-to-email count excludes review suggestions. For a lead with no website this feature has no source to read.

## Offline email comparison

Run `python scripts/benchmark_contacts.py` from the repository root. The script compares selection by the existing qualifier with review on the same pages and optional deeper checks on eligible misses. Counts include all 24 fictional sites. Eight have no suitable public address. A business is counted once when its expected email is found.

| Stage | Correct sites | Share of 24 | Expected addresses found | Extra page attempts at this step |
| --- | ---: | ---: | ---: | ---: |
| Existing selection | 9 | 37.5% | 9/16 | 31 initial |
| Review existing pages | 13 | 54.2% | 13/16 | 0 |
| Include deeper checks | 16 | 66.7% | 16/16 | 16 |

No unexpected email appeared in this set. The four additional addresses from existing pages were in written-out text, organization metadata, person metadata and a split address. Leadership, a nested directory and a late contact link accounted for three further finds. The split address case was used to improve the implementation, so this set is a regression check. It measures neither live site availability nor how often a business publishes an email.

## Offline role comparison

Run `python scripts/benchmark_contact_roles.py`. Twenty fictional examples contain two named staff roles each. The preferred role is a judgment recorded in the script. Each case runs twice with reversed staff order. Both orders must place the preferred role first.

Before the Portland refinement, the engine offered a role on 20/20 examples and placed the preferred role first in both orders on 16/20. Security cameras, event catering, fleet repairs and printed brochures depended on listing order. Both candidates were ordinary staff matches in these cases. After adding service vocabulary and prioritizing specialist roles over general office roles, the same examples score 20/20. These examples have been used for tuning. No purchase authority was verified. The test supplies simple staff listings and does not measure extraction on arbitrary websites.

## First live comparison and future validation

The [Portland benchmark](portland-contacts.md) covers 300 businesses across 20 categories. It reports a candidate email at 61 businesses and a staff role at 24. This first sample was used to refine extraction. A new independent sample with separate evidence review is needed to measure precision and generalization.
