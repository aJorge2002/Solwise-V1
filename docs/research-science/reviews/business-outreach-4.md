# Independent test 4, business outreach (2026-12-23, late evening)

By a fourth tester who did not write the code. Their words, unchanged.

**Fourth independent test of Leads.** Offline, demo mode, invented data, no project files changed.

**COUNTS**

| Test | New | Live |
|---|---|---|
| 20 good sites: ready / held / skipped | 18 / 2 / 0 | 19 / 1 / 0 |
| 20 bad sites: ready / held / skipped | 8 / 10 / 2 | 17 / 2 / 1 |
| Bad ready: cleaning / booking and phone | 3 / 5 of 10 each | 7 / 10 |
| 20 refusals held | 16 (common 11 of 12, rare 5 of 8) | 1 |
| 25 innocent sentences left ready | 24 | 25 |
| 8 closed or moved, held | 4 | 0 |
| 8 "still open" sentences left ready | 7 | 8 |
| 10 wrong / 12 right business types, correct | 8 / 10 | 0 / 11–12 |
| Opt-out checks | 21 of 22 | not run |

Approving a held lead wrote a draft 42 of 42 times. "Common" and "rare" are my judgement.

**THIRD REPORT**
- **Refusals:** mostly fixed.
- **Type check, booking and phone sellers:** partly.
- **Approving held leads:** fixed, misread refusals included.
- **Reason shown:** partly (below).
- **Wrong businesses, closed or moved:** partly.

**HIGH**
1. **Hold reason hidden for booking and phone sellers.**
   - Input: "No soliciting." or "We are now permanently closed."
   - Lead page: "No email published. You can call them", beside "Approve and write… to mirelle@…". No reason.
   - The reason was missing on 17 of 17 such leads. They are also absent from "Held for you". The run page has the reason only inside closed details, with no Approve button.
   - Cleaning, website design, bookkeeping and SEO: correct, 25 of 25.
   - An owner can unknowingly approve someone who refused.
   - Cause: `work_outreach_lead.html:36` prints the reason only when `steps` is empty; `worklist.steps` returns "call" here.
2. **Refusals quoted back at the business.** "Stop asking us about online booking" was ready, opening: *Your website says, "Stop asking us about online booking."* Same for "Please stop calling us about commercial cleaning" and "We already have a commercial cleaning company". Right: hold, never quote. Live does this for cleaning; for booking it is new. (`drafting.py:318`, `qualify._Refusal`)

**MEDIUM**
- **Closed or moved, still ready** (`qualify.says_closed`): "Ironside Gym closed on September 30"; "This location is closed"; "we have shut down"; "We have closed our Fresno office"; "based in Boise, Idaho and no longer work in California".
- **Wrong type, still ready** (`buyer_type._found`): daycare licensing consultants, tenants' group, salon furniture outlet, hot tub dealer, mechanic school, laundromat sales site, roofing leads seller. The hot tub dealer and school could plausibly buy phone or booking help.
- **Refusals missed:** "For customer inquiries only. No vendors." (common); "If you're an SEO company, save your time and ours"; "We already have a web person"; "not looking to switch".
- **Opt out lost:** someone deletes their data before the agency exists, then leaves; a colleague can email the opted-out person.

**LOW**
- **Held wrongly:** "no longer accepting new patients on Medi-Cal"; "road… closed for repairs"; four good businesses with plain titles, such as "Piano lessons for kids and adults".
- Nearly every draft is the same plain text.

**WORSE THAN LIVE:** one fewer good lead ready in 20, and points 1 and 2 for booking and phone sellers. No shortage of ready leads.

**NOT TESTED:** real websites, Gmail, the business list, the AI writer, hotels, hidden text, false edits, wrong names. RapidFuzz was a stand-in. My sites are short and clearly titled, so real results may be lower. I read the rules before writing sentences. Opt-out scripts were the third tester's, with new names and businesses.

**VERDICTS**

**(a) Release today in place of live: YES.** Live drafts to almost every refuser, closed business and wrong type with no warning; this holds most of them. Nothing I found reaches more wrong people than live. Fix point 1 first if possible: always print the reason, and drop the false "No email published". It does not block release.

**(b) Rely on it without reading each email: NO.** 8 of 20 bad sites were ready, half the closed or moved wordings pass, and some emails quote a refusal back.
