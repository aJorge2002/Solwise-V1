# Value lift: four free changes (design, 2026-11-26; owner: "1-4 end-to-end")

From the follow up list after `docs/evaluations/2026-11-26-product-value.md`; none needs a new paid service.

1. **Lead audit page.** `/a/<token>` (public, signed hex token, `noindex`, read only): the lead's own cited brief (what
   they do, rating, hours, the cited signals, the needs that fit). Every researched lead's email ends with "What we
   found about <business>: <link>". Ruling: only researched leads (with a brief) get the link; a deleted search makes
   the link a 404; the page never shows an email address or another business.
2. **Won to paid.** The Won form gains an optional monthly price. With it (and money set up, `billing.manage`), the new
   client gets a retainer named "<service> for <business>" and the notice links to its pay link on Money.
   Ruling: no new sending path; the user pastes the pay link into their reply (Gmail), as with any retainer today.
3. **What Solwise did.** The results report and its email lead with recorded wins above zero: calls answered by the AI
   receptionist, messages answered by AI, agent follow ups sent, jobs booked online, jobs done, review asks, deals won.
   Ruling: recorded counts only, no money estimate per call (evidence or nothing).
4. **Import from GoHighLevel.** A file with GoHighLevel's "Contact Id" column is read as a GoHighLevel export: its
   bookkeeping columns are skipped, tags split on commas, "DND" true opts the contact out of email, texts and calls.
   Ruling: contacts only (pipelines and opportunities stay manual); DND never opts anyone in.

## Review (one, Opus) and fix pass

0 Critical, 4 Important, 4 Minor, all fixed with failing tests first (`tests/test_value_lift.py` review block):
I1 a business name with a dash never enters the email footer ("your business"); I2 a file is read as GoHighLevel
only with "Contact Id" plus DND, Last Activity or Date Added; I3 DND is applied after every column and an opt out is
never undone by a merge; I4 any DND value but a clear no opts out; M5 audit page needs show their source (no source,
not shown); M6 an AI reply waiting for approval is not counted as answered; M7 audit links only for http and https;
M8 Won says when a price was not used, and a refusal is in plain words.
