# Project 2: Email and phone service (design)

Date: 2026-11-22. Status: draft for owner approval. Not built. Builds on project 1
(`docs/superpowers/specs/2026-11-22-crm-foundation-design.md`), which must be committed before building starts.

## Why

Solwise is replacing GoHighLevel (GHL) so the agency runs everything from Solwise (owner, 2026-11-22). Project 1 gave
client accounts and contacts. Project 2 lets each client business talk to its own customers **in the client's name**:
email from the client's domain, a phone number per client, missed-call handling, two-way texting with carrier
registration, and one inbox. It is the base for the free week (missed calls to the AI receptionist, call follow-up),
project 3 (review requests), project 4 (forms and chat into the inbox) and project 5 (automations).

## Decisions made with the owner (2026-11-22)

1. **Solwise owns each client's phone number and calls**, through Twilio (not Retell).
2. **Existing numbers: forward missed calls, port later.** The client keeps their public number at their carrier and
   turns on "forward when busy or unanswered" to their Solwise number. Porting the number into Solwise is built as an
   upgrade path, not the day-one setup.
3. **How it runs: in the Solwise app plus a Twilio safety net.** Twilio and Amazon calls arrive as webhooks in the
   existing app; a background worker thread in the same process sends queued messages. Each Twilio number has a fallback
   instruction so a missed call still reaches the client's Retell receptionist while Solwise is restarting or down.

4. **Who may be contacted first (owner, after the builder check):** a member or approved agent may **start** a text
   only with a contact whose `sms` consent is `opted_in`; may start an email with a contact whose `email` consent is
   `opted_in` or `unknown` (every email carries an unsubscribe link); never with `opted_out` or an undeliverable
   address. **Replies** to a customer who texted, emailed or called first are allowed on that channel unless opted out.
   Checked when queued and again when sent. The A2P campaign says customers opt in through the client's forms, by
   texting first, or verbally (recorded with evidence).
5. **Clients without an EIN are supported (owner):** the texting registration step offers both Twilio paths: Standard
   brand (EIN) and Sole Proprietor brand (no EIN; the owner confirms with a one-time code sent to their cell phone; one
   campaign and one number, low volume). The form asks which applies and shows only that path's fields.

## Calls I made (owner may overrule; marked *my call*)

- One Twilio account for the agency, **one Twilio sub-account per client account**; usage tracked per client for
  re-billing. Selling later: each agency gets its own account the same way.
- Email through the agency's **Amazon SES** account (US West, `us-west-2`); each client's sending domain verified there.
  Replies come back through a reply domain Solwise controls (see Email).
- **No new dependencies.** Twilio and SES are called with small signed HTTPS clients (stdlib `urllib`, Twilio basic
  auth, AWS Signature Version 4), like `integrations/http.py`. Tokens for sub-accounts are sealed with the existing
  Fernet key (`GAMBIT_INTEGRATIONS_KEY`).
- Safety defaults: **STOP always works** (*builder-check call*: STOP opts that number out of texts from **that client**
  at once, recorded as `opted_out` on the contact's `sms` channel; Twilio itself then blocks texts to it until the person
  texts START, so SMS re-opt-in happens only through START, never by a member); **quiet hours** 8 am to 9 pm in the
  customer's time zone for anything not typed by a member at that moment: automatic sends **and agent sends** (queued
  until morning; a member's own typed reply goes at once); **missed-call text-back only to the
  caller who just called and never to an opted-out number**; **call recording off by default**, and when switched on a
  call starts with "This call may be recorded" (California needs everyone's consent).
- **Agents and messages**: an agent may reply in a conversation the customer started in the last 24 hours; starting a
  conversation, or sending to more than 25 people, waits on the Approvals page (project 1's rule).
- The inbox in project 2 covers **texts, emails and a call log**. Facebook, Instagram, Google and the website chat come
  in project 4.

## Goals

1. Per client: buy (or later port in) a Twilio number, set where calls go, and see every call in a log.
2. Missed calls (forwarded from the client's carrier, or unanswered on the Solwise number) go to the client's Retell
   receptionist and trigger the missed-call text-back.
3. Two-way texting from the client's number once its carrier registration (A2P 10DLC) is approved; Solwise collects the
   details, submits them to Twilio and shows the status.
4. Email to customers from the client's own domain once its DNS records check out; customer replies land in the inbox.
5. One inbox per client: conversations per contact across text, email and calls; members (and allowed agents) read and
   reply. Unknown senders become contacts.
6. Every send respects consent, STOP and quiet hours, and is logged; per-client usage and cost are visible.
7. Messaging keeps working through a restart; a stalled worker or failing webhooks raise an alert to the owner.

## Non-goals (later projects)

- Automations and sequences (project 5). Project 2 has exactly one built-in automatic reply: the missed-call text-back.
- Review requests (project 3), forms/booking/chat widget and social inboxes (project 4).
- Retell call data, AI summaries and results reports (project 6). Project 2 only routes calls to Retell's number.
- Bulk marketing campaigns; mass email newsletters. Sending to many people at once is limited to what agents and members
  can do with project 1's bulk rules.
- Toll-free numbers, international numbers, WhatsApp, a phone app (project 8).

## Anti-goals

- A text or email reaches someone who opted out, or arrives outside quiet hours from an automatic send.
- A customer's text, call or email is lost because Solwise was restarting.
- One client's messages, numbers or recordings are visible from another client account or agency.
- Twilio or AWS secrets, sub-account tokens or message contents appear in logs or error pages.
- Messaging changes anything for existing owner accounts that are not agency members.

## Constraints

- Everything from project 1's design stays: one service layer, actors, roles, agents and approvals, the activity log,
  owner-approved schema, `crm.db`, tests in pytest with fake providers (no network in tests).
- **New architecture-rule exception (needs owner approval with this design):** messaging services are called without a
  press in three cases only: (a) answering Twilio and Amazon webhooks; (b) the worker sending already-queued messages
  and polling registration and porting status; (c) the missed-call text-back. Only the hosts `api.twilio.com`,
  `messaging.twilio.com`, `trusthub.twilio.com`, `numbers.twilio.com` (and other `*.twilio.com` API hosts as needed),
  `email.us-west-2.amazonaws.com`, `sns.us-west-2.amazonaws.com` (subscription confirmation),
  `s3.us-west-2.amazonaws.com` (stored inbound email) and `serverless.twilio.com` (the fallback function). Everything
  else stays press-only.
- **CRM rule rewording (approved with this design):** contact details (phone, email) and message text are sent to Twilio
  and Amazon SES **only to deliver, receive or delete that contact's messages and calls**; never to any other service,
  log or AI prompt.
- Webhooks are public endpoints (no sign-in, no CSRF) and **must verify the sender**: Twilio's `X-Twilio-Signature`
  (HMAC-SHA1 of the full URL and form fields with the account's auth token) and Amazon SNS message signatures (from
  the SNS signing certificate on an `sns.*.amazonaws.com` host). Unverified requests get 403 and are logged without body.
- Webhook URLs are built from `GAMBIT_PUBLIC_URL` (https://solwise.org on the server); the Cloudflare tunnel already
  exposes the app. Local development uses demo mode (fake providers) only.
- Waitress, one process, 8 threads (Dockerfile). The worker is one daemon thread started with the app; it must survive
  being the only one (an advisory lease row in `crm.db` prevents a second worker if a second process ever runs).
- Settings (*builder-check call*): **messaging credentials are stored per agency**, not in env, because Twilio
  sub-accounts cannot have sub-accounts, so each agency sold later brings its own Twilio main account. A new
  `agency_messaging` row per agency holds the Twilio main account SID and sealed auth token, the AWS key pair (sealed,
  an IAM user limited to SES, SNS and the inbound-mail S3 bucket), the inbound S3 bucket name, and the **agency's own
  sending domain and from-address for alert emails**; set with `python -m gambit.crm.admin set-messaging`. Env keeps
  only `GAMBIT_INTEGRATIONS_KEY` (sealing), `GAMBIT_SES_REPLY_DOMAIN` (for example
  `reply.solwise.org`), `GAMBIT_MESSAGING_MODE` (`demo` or `live`; demo uses fakes and a local outbox, like
  `GAMBIT_OUTREACH_MODE`). A half-set group stops startup (same rule as calendars and billing).

## Design

### Per-client setup (Messaging settings page, owner/admin)

A checklist-style page per client account, each step showing its status:

1. **Phone number**: search available local numbers by area code (Twilio Available Phone Numbers API), buy one into the
   client's sub-account (created on first use). Shows the number and the client's monthly cost.
2. **Where calls go**: the client's business phone (to ring first, for calls placed straight to the Solwise number),
   ring time (default 20 s), the client's Retell receptionist number (optional; without it, unanswered calls go to
   voicemail recorded by Twilio), the missed-call text-back message (default: "Sorry we missed your call! This is
   {business}. How can we help? Reply STOP to opt out."), recording on/off.
3. **Forwarding instructions**: carrier-specific instructions for "forward when busy or unanswered" to the Solwise number
   (common codes for AT&T, Verizon, T-Mobile, and a generic line), and a **Test** button that places a test call so the
   owner can confirm forwarding works.
4. **Texting registration (A2P 10DLC)**: Standard (EIN) or Sole Proprietor (no EIN, see decision 5); a form for the client's legal business name, EIN when it has one, business type, address,
   website, contact person, use case (default "customer care and missed-call follow-up"), sample messages and how
   customers opt in. Solwise submits brand, campaign and messaging service through Twilio's Trust Hub and A2P APIs, then
   polls status daily and on a Refresh press. States: not started, submitted, in review, approved, rejected (with
   Twilio's reason and what to fix). Texts cannot be sent from the number until approved; incoming texts still arrive.
5. **Email domain**: the client's sending domain (for example `valleyplumbing.com`) and from-name. Solwise creates the
   SES identity and shows the DNS records to add (DKIM CNAMEs, a custom MAIL FROM MX/TXT, and a suggested DMARC TXT if
   none exists). A Check button re-reads SES verification status. Until verified, email cannot be sent for that client.
6. **Port the number (later upgrade)**: collect the current carrier, account number, PIN, billing name and address, a
   copy of a recent bill, and the **authorized person's name and email** (Twilio emails them the Letter of Authorization
   to e-sign; status shows "waiting for signature"), and the **cell phone to ring after the port** (the old line stops
   ringing once its number moves); submit a port-in request through Twilio's porting API; track status and the firm order date.
   After the port completes, the ported number becomes the main line and the temporary Solwise number can be released.

Each step writes activity rows. Secrets collected here (EIN, carrier account PIN) are stored sealed and shown masked.

### Calls

Every Solwise number's voice webhook is `POST /hooks/twilio/voice`, with the fallback URL set to a small **Twilio
Serverless function deployed in the client's sub-account** (*builder-check call*: TwiML Bins cannot be created through
the API). The function reads the Retell number from its environment variable and dials it, or records a voicemail if
there is none; Solwise redeploys the function's environment when the Retell number changes. The SMS fallback is the same
service's second function, which returns an empty response (the message stays in Twilio's log for back-fill).

- **Call arrives forwarded from the client's carrier** (*builder-check call*: decided by the number's mode, since
  US carriers often omit `ForwardedFrom`; a number in forwarding mode treats every call not from the business phone as
  already missed): the business already missed it. Solwise logs the call,
  sends the missed-call text-back (rules below), then connects the caller to the Retell number (or voicemail).
- **Call placed straight to the Solwise number** (main-line mode, after porting or for a client who advertises it):
  ring the business phone for the ring time with **call screening** (*builder-check call*): the person who picks up
  hears "Call for {business}, press 1 to answer"; only a press of 1 connects (recording per setting). No press,
  voicemail picking up, busy or no answer all take the same missed-call path.
- **Status callbacks** update the call log: from, to, duration, answered or missed, recording link (recordings stay in
  Twilio and are fetched through Solwise for signed-in members only; deleting a contact deletes their recordings at
  Twilio).
- Every call creates or matches a contact by phone (project 1's normalization) and appears in that contact's
  conversation.

### Texts

- **Outgoing** texts go through the client's Twilio Messaging Service (created with the A2P campaign). Each send is a row
  in the **outbox** first: the worker sends it, Twilio status callbacks (`queued`, `sent`, `delivered`, `undelivered`,
  `failed`) update it, and the price Twilio reports is stored for usage.
- **Incoming** texts (`POST /hooks/twilio/sms`) are stored, matched to a contact (created if new, source
  `inbound text`), and shown in the inbox. Pictures (MMS) are kept as Twilio media links, fetched through Solwise.
- **STOP, UNSUBSCRIBE, CANCEL, END, QUIT** (and HELP, START) are handled by Twilio's opt-out handling on the Messaging
  Service; Solwise also records `opted_out` (or `opted_in` for START) for the `sms` channel with source `reply` and the
  message text as evidence, and refuses to queue texts to opted-out numbers.

### Email

- Sending uses SES (v2 `SendEmail`) from `{from_name} <{local_part}@{client domain}>`, with a `Reply-To` of
  `c{conversation id}.{random}@{GAMBIT_SES_REPLY_DOMAIN}` so replies route back to the right conversation.
- **Receiving** (*builder-check call*): an SES receipt rule on the reply domain **stores each incoming email in an S3
  bucket and notifies an SNS topic**, which posts to `POST /hooks/ses/inbound`. Solwise verifies the SNS signature,
  fetches the stored email from S3, parses it (stdlib `email`), keeps the text part (and a cleaned HTML fallback), drops
  quoted history where it can, and adds it to the conversation; attachments are listed, not kept. Because the email
  waits in S3, nothing is lost while Solwise is down: on startup the worker reads any stored emails it has not
  processed. The bucket deletes mail after 30 days (lifecycle rule).
- **Bounces and complaints** come through an SNS topic to `POST /hooks/ses/events`: a hard bounce marks the email
  address undeliverable; a complaint records `opted_out` for `email`. Both stop future sends to that address.
- Every outgoing email carries the client's business name and postal address and an unsubscribe link (reusing the
  outreach signed-token pattern), recorded as `opted_out` when used.

### Missed-call text-back rules

Sent only if all are true: the caller's number is a valid US/Canada mobile or landline that can receive texts (Twilio's
error on a landline is recorded, not retried); the client's texting registration is approved; the caller is not opted
out of `sms`; no text-back went to this caller for this client in the last 24 hours; it is within quiet hours (otherwise
queued until 8 am the caller's local time, using the client's time zone when the caller's is unknown). It is treated as a
reply to the customer's own call (conversational), so it does not need prior opt-in; it always includes "Reply STOP to
opt out."

### The inbox

- `/agency/c/<client>/inbox`: conversations newest first, unread counts, filter by channel and unread; one page per
  conversation showing texts, emails and calls in order, with reply boxes for text and email (only the channels the
  client has set up and the contact has not opted out of).
- A conversation belongs to one contact in one client account. Members see the inboxes of clients they can see; staff
  may read and reply; agents need `message.send` (new catalog action) and follow the agent rules above.
- New catalog actions: `message.send`, `message.read` (staff, owner, admin; agents only if allowed), `messaging.setup`
  (owner, admin; never agents). `message.send` by an agent to a contact without an inbound message in the last 24 hours,
  or to more than 25 contacts, is queued for approval.
- The sidebar "Clients" item shows a dot when any visible client has unread messages.

### Outbox and worker

- Every outgoing text or email is an outbox row: client, contact, channel, body, `send_after`, status (`queued`,
  `sending`, `sent`, `failed`, `cancelled`), attempts, provider id, idempotency key, error. Sends are checked again at
  send time (consent, STOP, quiet hours, registration and domain status) so a queued message never goes out after an
  opt-out.
- The worker wakes every 5 seconds, claims due rows with an `UPDATE ... WHERE status = 'queued'` lease, sends, and
  retries transient failures 3 times with backoff (1, 5, 30 minutes). A row stuck in `sending` for 10 minutes is
  checked against the provider before any retry, so nothing is sent twice.
- The worker also polls A2P, porting and SES identity status once a day per pending item.

### Webhook safety and durability

- Each webhook verifies the signature, then stores the raw event in `webhook_events` (provider, event id, received at,
  status) **before** acting, and answers Twilio quickly. Duplicate event ids are ignored. A failed handler leaves the
  event as `failed` for the worker to retry.
- If Solwise is down: Twilio sends an incoming text's webhook once to the fallback (which accepts it) and **does not
  retry status callbacks**. So on startup, and every 15 minutes, the worker **back-fills** from Twilio's message and call
  list APIs for the last 24 hours: incoming messages and calls Solwise does not have, and the final status and price of
  any outbound message or call still not final. Emails wait in S3 (see Email). The SNS subscription uses a delivery
  policy retrying for about an hour, but S3 is what guarantees nothing is lost.
- **Signatures use the sub-account's token** (*builder-check call*): the verifier reads `AccountSid` from the posted
  fields, looks up that client's sealed sub-account token (or the agency's main token), then checks
  `X-Twilio-Signature`. An unknown `AccountSid` is refused.

### Health and alerts

- `/healthz` (exists) gains a messaging block: worker heartbeat age, queued and failed counts, last webhook time.
- If the worker heartbeat is older than 2 minutes, or more than 5 webhooks failed in 10 minutes, or a send has failed 3
  times, Solwise emails the agency owners (through SES, from the agency sending domain in `agency_messaging`) at most
  once an hour.
- An outside uptime check (a free monitor pointed at `/healthz`) is recommended in the deploy guide; choosing and setting
  it up is the owner's.

### Usage and cost

- Each message and call stores the price Twilio reports (or the published rate until the price arrives); each email
  counts at the SES rate. Monthly fees (numbers, A2P campaign) are recorded when bought.
- `/agency/c/<client>/usage`: this month and last month, by kind, with totals in USD; `/agency/usage` sums all clients.
  No markup logic in project 2 (re-billing is project 7).

### Data (`crm.db` version 2, additive migration)

New tables, all with `agency_id` and `client_id`:

- `messaging_accounts` (per client: Twilio sub-account SID, sealed token, messaging service SID, A2P brand/campaign
  SIDs and status, status reason, last checked)
- `phone_numbers` (number in E.164, Twilio SID, mode `forwarding` or `main_line`, business phone, ring seconds, Retell
  number, text-back message, recording on, screening on, fallback service SID, monthly price, status, released at)
- `agency_messaging` (see Settings)
- `email_domains` (domain, from name, local part, SES identity status, DNS records JSON, last checked, verified at)
- `conversations` (contact, last message at, unread count, last inbound at)
- `messages` (conversation, channel `sms`/`email`, direction, body, subject, media links JSON, provider id, status,
  error, price, sent/received at)
- `calls` (conversation, from, to, direction, forwarded from, answered, duration, recording SID, price, Twilio SID)
- `outbox` (see Outbox)
- `webhook_events` (provider, event id unique, kind, received at, status, attempts, error; payload kept 30 days then
  deleted)
- `undeliverable` (channel, address, reason, at)
- `port_requests` (number, carrier, sealed account details, status, firm order date, Twilio SID)
- `usage` (client, month, kind, quantity, cost in micro-USD)
- `worker_lease` (one row: holder, heartbeat at)

Deleting a contact (project 1) also deletes their conversations, messages, calls and outbox rows, and asks Twilio to
delete their recordings and message bodies (best effort, logged). Deleting a client releases its numbers at Twilio after
a typed confirmation that says texts and calls to those numbers will stop.

### Pages

- `/agency/c/<client>/messaging` (setup checklist, owner/admin)
- `/agency/c/<client>/inbox` and `/agency/c/<client>/inbox/<conversation>`
- `/agency/c/<client>/calls` (call log with filters: missed, answered, recorded)
- `/agency/c/<client>/usage` and `/agency/usage`
- The contact page (project 1) gains the conversation and calls for that contact.
- Public webhooks: `/hooks/twilio/voice`, `/hooks/twilio/voice/after`, `/hooks/twilio/status`, `/hooks/twilio/sms`,
  `/hooks/ses/inbound`, `/hooks/ses/events`, and the email unsubscribe page.

## Before testing live (owner, outside Solwise)

- Twilio: upgrade the account (add a card), and complete the **primary customer profile** in Trust Hub as an ISV
  (needed before Twilio accepts each client's brand).
- AWS: request **SES production access** (leave the sandbox) in `us-west-2`; verify the agency's own sending domain;
  create the IAM user, inbound S3 bucket and SNS topics (exact steps go in `docs/deploy-lightsail.md` with the build).

## Build order (each a shippable step)

1. Settings, demo mode, signed clients for Twilio and SES, webhook verification, `webhook_events`, worker and outbox,
   schema v2, health block.
2. Phone numbers and calls: buy, routing, fallback, forwarding test, call log, recording.
3. Texting: A2P registration flow, messaging service, send and receive, STOP, missed-call text-back.
4. Email: SES domains, sending, inbound replies, bounces and complaints, unsubscribe.
5. Inbox pages and agent `message.send` rules, usage pages.
6. Porting.

## Testing

pytest with fake Twilio and SES providers (recorded request shapes, no network), a fake clock for quiet hours and
retries. Must cover: webhook signature checks (valid, wrong token, altered field, replay of a stored event id); STOP and
START; quiet-hours queueing across time zones; the text-back rules (once per 24 h, opted out, landline error, not
registered); the outbox never sends after an opt-out queued earlier; a send stuck in `sending` is not sent twice;
another agency's or client's conversations, calls and recordings are 404; agents' `message.send` 24-hour and 25-contact
rules; contact delete removes messages and asks Twilio to delete recordings; back-fill after downtime; half-set settings
stop startup; demo mode never touches the network.

## Success

On the live server with real Twilio and SES: the owner sets up one real client: buys a number, sets forwarding on a
test phone, places a call that goes unanswered, sees it in the call log, the caller gets the text-back (after A2P
approval), replies, and the reply appears in the inbox; an email sent from the client's verified domain is answered and
the answer appears in the same conversation; STOP stops texts; usage shows the costs.

## Left to the builder

Exact module split under `src/gambit/messaging/` (suggested: `twilio.py`, `ses.py`, `sigv4.py`, `webhooks.py`,
`worker.py`, `outbox.py`, `inbox.py`, `setup.py`); page layouts within the agency design; carrier forwarding code list
wording; how quoted email history is trimmed; index choices; retry backoff details within the stated limits.
