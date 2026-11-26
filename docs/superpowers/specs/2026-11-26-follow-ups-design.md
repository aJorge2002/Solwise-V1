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

## Review (one, Opus) and fix pass

1 Critical, 5 Important, 4 Minor; all fixed with tests (`tests/test_outreach_followups.py` review block):
1 deleting a search deletes its follow ups, a search with an open follow up cannot be deleted, a follow up needs a sent
first email (and new follow up ids never reuse an old one); 2 Edit checks the follow ups; 3 Write it again replaces
them; 4 follow ups use the same public address check as first emails (localhost and dashes refused); 5 a restart mid
send marks it uncertain and Leads asks "Did these follow ups go out?"; 6 the first email's Gmail thread, Message-ID and
sending address are recorded, follow ups join that thread (Gmail `threadId`) and are held if a different Gmail is
connected; 7 only due follow ups can be sent; 8 day 3 and day 7 count from when the first email was sent; 9 the checks
use the prompt's word ranges (30 to 70, 25 to 50); 10 migrations from v3 and v4 tested.
