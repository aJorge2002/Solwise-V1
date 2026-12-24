# Second independent test of the business outreach (2026-12-23, evening)

By a second tester who did not write the code, in demo mode with the network blocked. Their words, unchanged.

**Second independent test of Leads: offline, demo mode, fictional data. I changed no project file, and the Leads code did not change while I tested.** Files are under `src/gambit/outreach/`. The new cases are deliberately hard, so read the counts as weak spots, not real-world rates.

**COUNTS**

| First tester's finding | Original cases | New variations |
|---|---|---|
| Opt outs, whole agency | fixed | 20 of 22 checks right (all opt-out checks) |
| Delete all my data | fixed | right |
| Untrue "no booking / no chat" | 5 of 5 fixed | 0 of 15 right |
| Wrong names | 4 of 4 fixed | 5 of 9 right |
| Refusals | 2 of 2 fixed | 2 of 10 respected |
| Sellers sent to competitors | fixed on Leads form | 19 of 20 right |
| Address as opener | fixed | right |
| Wrong businesses | profile searches only | see sites |
| Planted text | 2 of 2 fixed | 2 of 6 right |
| Unrelated needs | fixed | partly |
| False edits | 5 of 5 held | 0 of 10 held |
| Named customers | 7 of 7 fixed | 6 of 17 right |
| Proposals | 3 of 3 fixed | 6 of 8 right |

- **40 new sites, searched by customer type:** 11 right. 9 of 20 good buyers got in; 2 of 20 bad ones were kept out. The code before these fixes scores 16 on the same sites (16 good in, 0 bad out). On the first tester's own 40, the new code scores 38.
- **30 drafts:** 27 sendable, with no false statement or wrong name, and none held.
- **25 edits:** 5 of 15 false ones held; all 10 honest ones passed. Of 12 further honest lines, 5 were wrongly held.
- **20 services:** the Leads form got 4 right, asked on 16 and got 0 wrong. The profile page got 13 right, asked on 5 and got 2 wrong.

**CRITICAL**
- **The wrong-business fix does not run on the main Leads form.**
  - With a kind picked or guessed, 18 of the first tester's 24 bad businesses in those kinds are still drafted, including Rooftop Grill as a trade.
  - Through the web pages, Valley Dental Lab and "Top 10 Best Dentists" were counted ready, drafted and sent to the test outbox.
  - Cause: `sources.listed_candidates` records no type for these searches, and `buyer_type.check` then drops every "no".
- **Refusals in other words are still emailed** (`qualify.NO_PITCH_RE`). All of these were drafted:
  - "Salespeople, please do not contact this office."
  - "Vendors: kindly refrain from emailing us."
  - "We are not interested in marketing services of any kind."
  - "Any sales pitch sent to this address will be reported as spam."
  - "No aceptamos correos de ventas."
- **Untrue needs** (`needs.site_needs`).
  - Pages with "Check availability", "Find a time that works", "Join the waitlist online", "Reserva tu mesa", a "Book Now" image or a booking frame still got "I did not see a way to book".
  - "Send us a text", "Start a chat" and a "Chat" link still got "I did not see a chat".

**HIGH**
- **The fixes turn away good buyers the old code accepted (7 of 20).**
  - "The Best Coffee in Fresno" and "Best Pizza in Fresno" are read as directories, "120 offices managed" as a chain, and Oak Vet Center as a veterans center (`buyer_type`).
  - "We do not accept HMO plans from outside insurance providers" and "no vendors fee" are read as refusals. A bakery that moved within Fresno is read as closed (`qualify`).
  - The cafe's card says its home page does not call it a cafe, which is false. Neither lead I opened offers Write email.
- **An opt out is lost in one case.** If it was recorded before this update, or before the agency existed, and that member then leaves, the agency can email the person again. I did it both ways. `store._KEPT` copies old opt outs under the person only. Fix: also record them for the agency.
- **Wrong names** (`qualify._person_at`): "Hi Carol" (testimonial without quote marks), "Hi Walter" (founder who died), "Hi Best" ("Best Dentist, Owner operated"), "Hi Karen" (retired).
- **False edits pass** (`checks.copy_problems`): "Your manager told me to write to you", "Thanks for the call yesterday", "You signed up to hear from us", subject "Second notice".
- **Closed or moved is missed:** "the practice is closed", "served our last cup", "our only office is in Bakersfield".

**MEDIUM**
- Text hidden by styling is quoted as "Your website says…" (`htmlparse`).
- 18 of 30 drafts are so plain they give no reason for writing: "I am writing to X in Fresno about Y", one fact, a question. They are true but interchangeable.
- The 3 unsendable drafts:
  - Live music booking: "I did not see a way to book a job" (`needs._BOOKS`).
  - Spanish translation: quotes the clinic's own translation team back to it.
  - A long service: the subject is cut to "…tax preparation for small".
- Honest lines held: "It would be good to talk with you", "nice to meet you in person one day", "Our first call is free".
- The profile page still suggests the seller's own trade in 5 of 8 tries ("we are electricians", "I am a dentist").
- Proposals: "Our last website cost $45,000" is read as the budget; "Word Press" escapes the exclusion.
- "Google ads for florists" (also jewelers, caterers, house painters) suggests HVAC first.

**LOW**
- An opt out landing at the last moment is respected, but the page says only "Saved 0" and the email stays accepted.
- The address "1 2 3" sends.
- Demo mode still says "Email sent".

**WORKS**
- Colleagues, later joiners, client users, typed addresses and waiting follow ups all behaved correctly.
- Two colleagues pressing Send together sent one email per person.
- Removing a fact after Accept holds the email.
- All 13 pages opened, and all 6 access checks were refused.

**NOT TESTED**
- Live sites, Gmail, the real business list, the AI writer, paid research and the meaning model.
- Follow up text was placed by hand.
- RapidFuzz is not installed, so I used a stand-in.
- I did not run the project's test suite.

**VERDICT: No.** Opt outs are now nearly sound. What decides it is that the main form still emails the wrong businesses, plainly worded refusals are ignored, and drafts can still deny booking or chat that is on the page. The fixes mostly match the first tester's wording: 38 of 40 on those sites, 11 of 40 on new ones.
