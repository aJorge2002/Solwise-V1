# Independent test 3, business outreach (2026-12-23, evening)

By a third tester who did not write the code. Their words, unchanged.

**Third independent test of Leads.** Offline, demo mode, fictional data. I changed no project files, and the Leads code did not change while I tested. Paths are under `src/gambit/outreach/`.

**COUNTS**

| Test | New code | Live now |
|---|---|---|
| 25 good sites: ready / held / skipped | 19 / 6 / 0 | 23 / 2 / 0 |
| 25 bad sites: ready / held / skipped | 9 / 15 / 1 | 24 / 1 / 0 |
| 15 refusals respected | 4 | 0 |
| 15 innocent sentences left alone | 5 | 15 |
| Opt-out checks | 21 of 22 | most fail |

- Three hotel sites went straight through the engine, because customer types cannot search hotels.
- **30 drafts:** 28 sendable. No false statements, no wrong names. Two have broken grammar ("about live jazz trio for hire"). 26 give no reason specific to the business.
- **Edits:** 1 of 10 new false lines held; 10 of 10 honest lines passed.

**CRITICAL**
- **Refusals are still emailed.** Examples: "If you are selling something, this is the wrong address", "We will not reply to SEO or web design offers", "No se aceptan ofertas ni propuestas comerciales". `qualify._Refusal` needs a listed selling word.
- **The type check is skipped for some sellers.** For "phone answering service", 21 of the 25 bad sites were ready; for "online booking setup", 19. "We did not find a way to book" counts as proof (`runs._first_details`, `cards.strong`).

**HIGH**
- **Unconfirmed leads cannot be approved.**
  - `runs.work_through` saves the lead before `_first_details` marks it held. The log says "held for you", but 13 of 13 were stored without that reason, 11 of them as "qualified".
  - Those 11 have no approve button. Their page says "No email published" beside the address.
  - Of the 6 good held leads, only 1 can be approved.
- **A misread refusal is a dead end.** "Vendors at our spring market pay no booth fee" held a brewery. The sentence is shown, but there is no approve button, and typing the address gives "Only a lead can be given an address here."
- **Wrong businesses still ready:** a lawyer directory ("Browse 312 Law Firms"), a plumbers' union, a gym equipment repairer, laundromat brokers, accountants named Brewer. A contractor exam school passed on my filler heading "Clean and green".
- **Closed or moved is missed:** 0 of 4 new wordings, plus "Our final service was on October 31". Good businesses are skipped: "When the old Rialto Theater closed its doors in 1989…" (`qualify._GONE_RE`).

**MEDIUM**
- A Bakersfield groomer that mentions Fresno got "I am writing to Happy Tails Grooming in Fresno". This is false.
- Customer types found by name only get no type check: "Escape Room Builders" was ready.
- A vendor line under a contact block opens the email with their address and phone. Live does this too.
- Hidden or AI-aimed text was quoted in 4 of 6 tries.
- Someone who deletes their data before starting an agency, then leaves: a colleague can email the opted-out person. Also lost if a member is removed before anyone opens Home after the update.
- From code: emails say "reply unsubscribe", but nothing in the app records such a reply.

**LOW:** Card evidence can read "They call themselves: Menu".

**SECOND REPORT'S POINTS**
- *Fixed:* wrong names; the seven good buyers it named; proposals; honest lines held.
- *Mostly fixed:* the lost opt out.
- *Partly:* false edits; closed or moved; hidden text; the three bad drafts.
- *Not fixed:* plain drafts; suggesting the seller's own trade (5 of 8); florists.
- *Its criticals:* untrue booking and chat claims fixed; the main form and refusals partly.

**WORKS:** colleague, later joiner, leaver, before the agency, after deletion, first unsubscribe after a restart, two at once, and during a send.

**NOT TESTED:** live sites, Gmail, the real business list, the AI writer, paid research, the meaning model. RapidFuzz was a stand-in. I did not run the project's test suite.

**VERDICT: No.** Plainly worded refusals are still emailed, the type check disappears for sellers of booking or answering services, and the promised approval step is missing for most unconfirmed leads.

**SAFER THAN LIVE? Yes, clearly.** On the same material, live emails colleagues' opted-out contacts, writes "Hi Owner" and "I noticed no way to book", and respects no refusals. The cost is fewer good leads.

I assembled this part alone: live code plus `outreach/`, the two new `crm/service.py` methods, and the `same_business` block in `web/app.py`. Site and opt-out results matched the full branch. Without that `app.py` block, opt outs do not cover colleagues (from code). Include the `privacy.html` wording. Before release, I would make the hold save properly and give refusal holds an approve button.
