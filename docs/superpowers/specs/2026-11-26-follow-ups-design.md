# Follow ups for leads (design, 2026-11-26; owner: "2")

The same Claude call that writes a researched lead's email, call opener and text now also writes two follow ups:
day 3 (30 to 70 words, a different cited fact, one question) and day 7 (25 to 50 words, a polite last note). They are
held to the same copy checks (no dashes, no invented numbers, no banned phrases, one question). When the first email is
sent, the two are scheduled (`followups` table, outreach.db v5). On Leads, "Follow ups due" lists what is due; each is
sent only on the user's press, as a reply in the first email's Gmail thread (Re: subject, In-Reply-To the first email),
with the unsubscribe line. The second waits until the first is decided.

- Ruling: nothing sends by itself (the Outreach rule "nothing sends without Accept and Send" stands); due follow ups
  wait for a press. Why: user click only; cold email from the user's own Gmail.
- Ruling: "They replied" stops the rest for that lead; an unsubscribe stops every follow up to that address. Reply
  detection would need Gmail read access (`gmail.send` only today), so it is the user's press until that is approved.
- Ruling: drafts written before this change have no follow ups; nothing is scheduled for them.
- Ruling: the already contacted check does not apply to a follow up (it is the same conversation); every other send
  check does (unsubscribed, sender details, dashes).
