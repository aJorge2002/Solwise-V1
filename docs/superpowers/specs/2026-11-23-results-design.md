# Project 6: AI receptionist call data and results reports (design)

Date: 2026-11-23. Owner's direction: "finish all the projects ... whatever you deem best ... do not stop to ask".
Builds on projects 1, 2, 4 and 5. The builder's calls are marked *(call)*.

## Why

The free week promises "call summaries by email" and a "Day-7 results report"; the retainer promises a "monthly results
report". Missed calls already go to the client's Retell receptionist (project 2). This project brings what Retell learned
on each call back into Solwise (the conversation, the contact, a summary emailed to the business) and turns everything
Solwise records into one results report the agency can show or send.

## Decisions

1. **Retell webhooks.** `POST /hooks/retell` receives Retell's call events. It is verified with the agency's Retell API key
   (Retell signs the raw body with HMAC-SHA256; header `x-retell-signature`, `v=<ms timestamp>,d=<hex>`, refused when
   older than 5 minutes) *(call: shape from Retell's docs as remembered; check at the first live call)*. The call is
   matched to the client whose Solwise number dials that Retell number (`phone_numbers.retell_number` is the call's
   `to_number`), and to the caller's contact by phone (made when new, source "AI receptionist"). Kept: summary, whether
   the call succeeded, sentiment, length, transcript (shown only to members, deleted with the contact) and the recording
   link. Retell's later events for the same call update it; nothing is stored twice.
2. **Call summaries by email.** Each client can name an address (usually the owner's) that gets a short email after every
   AI receptionist call: who called, the number, the summary, and a link to the conversation. Sent from the agency's own
   sending address through Amazon SES *(call)*.
3. **Results report.** For any period (this month, last month, the last 7 days, or chosen dates), per client: calls (all,
   missed by the business, answered by the AI receptionist, voicemails), texts and emails sent and received, forms sent,
   bookings made, jobs done, no shows, new contacts, deals won and their value, review requests sent, and (owner and admin
   only) what it cost. Shown as a page made to print, and sent by email on a press or on the first of each month when the
   client has a report address and monthly reports on *(call)*.
4. **Settings.** The Retell API key is per agency, stored sealed (`python -m gambit.crm.admin set-retell`). The summary
   address, report address and monthly switch are per client, on the client's report page.

## Data (crm.db v5, additive)

`agency_ai` (sealed Retell key), `ai_calls`, `client_reporting`.

## Anti-goals

- A transcript or summary of one client's call is visible to another client or agency, or written to a log.
- A forged Retell event creates contacts or emails a business.
- A report counts another client's activity.

## Left to the builder

Report layout, email wording, how long transcripts are kept (with the contact; deleted with it).
