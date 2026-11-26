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
