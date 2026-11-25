# Project 4: Capture (booking, forms, website chat) (design)

Date: 2026-11-23. Owner's direction (2026-11-22, in conversation): go on to project 4; **there is only one main calendar in
Solwise**; approach approved: "one Calendar that holds everyone's appointments, synced both ways with each person's own
Google Calendar"; booking picks an exact time by default with an "I confirm each booking first" switch; the rest was
handed to the builder ("whatever you deem best ... do not stop to ask"). Builds on project 1 (CRM) and project 2
(messaging). Reviews (old project 3) are folded into project 5 (owner, 2026-11-22). Facebook, Instagram and Google
Business messages are a later project of their own (builder's call, owner: "whatever you deem best"): each needs Meta or
Google app approval that takes weeks.

## Why

A client business's customers reach it three ways besides calling and texting: they ask for a quote on a form, book a time
online, or chat on the website. Each must land in that client's Solwise inbox and contacts, so the agency's "get found and
booked" phase runs on Solwise and project 5 can follow up (reminders, quote follow-up, review after the job).

## Decisions

1. **One calendar.** The existing Calendar page (`/work/calendar`) stays the only calendar. Agency appointments are stored in
   `crm.db` (they are client data: CRM rules apply) and shown on that page next to the member's own events, with a filter by
   client and person. There is no second calendar page; the Agency area links to the Calendar.
2. **Bookable people.** Each client lists its bookable people ("calendar people", for example the plumber). They never sign
   in. Each has working hours, a time zone and how they hear of bookings: **Google Calendar** (connected once from a link
   the agency sends; two-way: their own events block times, bookings are written to their calendar) or **email** (a
   notice per booking). Agency members can also be bookable (same table, with their email).
3. **Booking types.** Per client: name, length, minimum notice (default 2 h), gap between jobs (default 15 min), how far
   ahead (default 30 days), who can be booked, and "I confirm each booking first" (default off: booked at once).
4. **Public pages** (no sign-in): `/b/<client-slug>` (booking types), `/b/<client-slug>/<type>` (free times for a week,
   then name, phone, email, note), `/b/m/<token>` (the customer sees, cancels or picks a new time), `/f/<client-slug>/<form>`
   (a form), `/w/<client-slug>` (the chat box page) and `/w/<client-slug>.js` (the snippet that adds the chat bubble).
   Forms, booking and chat may be framed by any site (they are made to be embedded); everything else keeps
   `frame-ancestors 'none'`.
5. **Forms.** Built by picking fields (name, phone, email, message, the client's custom fields) with required or optional,
   plus an optional "Text me about my request" box with the client's wording. Ticking it records an SMS opt-in with the
   exact wording, the form and the time as evidence. A submission creates or matches the contact (by email, then phone),
   is kept as a form submission, appears in the conversation, and the customer gets an instant "we got your request"
   email (or text if they opted in).
6. **Website chat.** A bubble from one snippet opens a small chat window (an iframe on Solwise). A visitor's first message
   creates a contact ("Website visitor") and a conversation; staff answer from the inbox; the window polls every 4 s
   while open. The window asks for a phone or email so the conversation can continue by text or email; given details are
   saved to the contact (or the chat is moved to the existing contact with that email or phone). No AI (project 6).
7. **Consent.** A booking or a form submission counts as the customer reaching out (on email, and on texts when they gave a
   phone for the booking or ticked the text box). Confirmations and the form auto-reply are replies to the customer's own
   action and go at once (not held for quiet hours); they are never sent to an opted-out or undeliverable address.
8. **Spam and abuse.** No CAPTCHA service: a hidden field, a signed time token (too fast = refused), and per visitor and per
   client limits in memory. Public pages answer the same "not found" for a wrong slug or a hidden form.

## Constraints

- Everything from projects 1 and 2: one service layer, actors and permissions, activity rows, another agency's or client's
  record is a 404, tests in pytest with fakes, no new dependencies, no dashes in page copy, US English, plain words.
- New public endpoints are reviewed in `tests/test_paid_endpoints_closed.py`; none can cause a paid call.
- **Architecture rule exception (with this design):** Google Calendar is called without a member's press in three cases:
  (a) a public booking page lists free times (free/busy of that client's connected people, cached 5 minutes), (b) a
  booking, change or cancellation writes to the person's Google Calendar, (c) the worker refreshes free/busy. Only the
  existing Google hosts. Tokens are sealed with `GAMBIT_INTEGRATIONS_KEY`.
- `crm.db` v3 (additive migration from v2): `calendar_people`, `booking_types`, `appointments`, `forms`,
  `form_submissions`, `chat_sessions`, `chat_messages`, and `client_accounts.slug`.
- Off unless messaging is on? No: capture works without messaging (confirmations are skipped when no channel is ready).
  It needs accounts on (the Agency area).

## Pages (members)

- `/agency/c/<client>/booking` (owner/admin): link and embed code, bookable people (hours, connect link, status), booking
  types. `/agency/c/<client>/appointments`: upcoming and past, filter by status; an appointment page: confirm, mark done,
  no show, cancel, note.
- `/agency/c/<client>/forms` (owner/admin): forms list, a form editor, embed code, submissions.
- `/agency/c/<client>/chat` (owner/admin): the snippet, the greeting, on or off.
- The inbox shows form submissions, appointments and chat messages in the conversation; the reply box offers "Chat" while
  the visitor's window is open (last seen in 2 minutes).
- The Calendar page shows appointments the member can see, filterable by client.

## Anti-goals

- A booking at a time the person is busy, or two bookings in the same slot.
- A public page that leaks another client's data, a contact's details, or anything about the agency.
- A form or chat that lets someone text or email strangers through Solwise.
- A second calendar page.

## Left to the builder

Page layouts, slot step (15 minutes), polling interval, cache times, the embed snippet's look, field limits.
