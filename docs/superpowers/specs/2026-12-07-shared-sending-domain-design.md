# Shared sending domain (like GoHighLevel's shared mail domain), design

Date: 2026-12-07. Status: waiting for the owner's approval.

## Why
A new client can't send any email until its own domain's DNS is added and Amazon SES verifies it. That can take
minutes or up to 72 hours, and many small business owners don't know where their DNS is managed. GoHighLevel avoids
this with a shared domain (`mg.msgsndr.com`) that every new sub-account can send from on day one, plus an optional
dedicated domain later. Solwise should do the same, so a client can email its customers right away.

## Goals
- A client with no verified domain of its own sends from a Solwise-owned shared domain immediately.
- A client's own verified domain is always used once it exists (it delivers better and looks like the business).
- Replies, the postal address footer and one-click unsubscribe work exactly as they do now.

## Non-goals
- No automatic DNS setup (Entri / Domain Connect). That is a later, separate piece.
- No change to texts.
- No new cost: SES stays at $0.10 per 1,000 emails, and the subdomain is free.

## Anti-goals (a failure even if it technically works)
- Client emails going out from `solwise.org` itself, which would put the owner's Gmail outreach
  (`adrian@solwise.org`) at risk.
- One client's mass email harming every other client's delivery without any limit.

## Approaches considered
1. **A separate domain (e.g. `solwisemail.com`)**: keeps the shared domain's reputation fully apart from
   solwise.org. It costs about $12 a year. The owner did not pick this.
2. **A subdomain of solwise.org, `send.solwise.org` (picked by the owner, 2026-12-07)**: free and ready
   today. Mail providers rate a subdomain partly on its own, but bad sending can still reflect on solwise.org, so
   the daily cap below matters.
3. **Reusing the existing `agency_messaging.sender_domain` (`solwise.org` on live)**: rejected. It would send
   from the root domain, which is the first anti-goal.

## Design
- **Setting:** a new per-agency setting `shared_domain` (a column on `agency_messaging`, set with
  `python -m gambit.crm.admin set-messaging --agency 1 --shared-domain send.solwise.org`). Per agency, because each
  agency's AWS keys are its own and the identity must be verified in that account. Empty means there's no shared
  sending (today's behaviour).
- **One-time setup (admin command):** `shared-domain --agency N` creates the SES identity for the shared domain
  through the agency's AWS keys, prints its DNS records (3 DKIM CNAMEs, MAIL FROM MX and SPF, and DMARC), and on a
  later run reports whether it's verified. The owner (or Claude, with the owner signed in) adds the records in
  Cloudflare once.
- **Which address sends:** when sending email for a client:
  1. the client's own verified domain, if it has one (unchanged);
  2. otherwise, if the agency's shared domain is set and verified: From `"<Business name>"
     <<slug>-<client id>@send.solwise.org>`, where the slug comes from the client's name (lowercase letters,
     digits and hyphens, at most 30 characters, with `client` used when the name gives nothing usable);
  3. otherwise, the send is blocked with the reason "email domain not verified" (as now).
- **Replies:** Reply-To stays `c<conversation>.<token>@<reply domain>`, so replies still land in the conversation and
  wake a listening agent. The From mailbox gets no mail; the Reply-To handles replies.
- **Daily cap:** at most 200 emails a day per client from the shared domain (UTC day, counted from sent rows).
  Over the cap, the send is held with the reason "shared sending limit reached for today (200); add your own
  domain to send more", and it is retried the next day the same way quiet hours are. A client's own domain has no
  such cap.
- **Phone and email page (step 5):** when the client has no verified domain but the shared one is ready, the page
  shows "Emails go out now as <Business> <address@send.solwise.org>. Add your own domain for better delivery." The
  existing add-domain form and DNS list stay as they are below it.
- **Activity:** each email sent from the shared domain says so in its sent record, so a later question like "why did
  this come from send.solwise.org?" has an answer.

## Left to the builder
- Exact column migration (crm.db v17 to v18) following the existing migration pattern.
- Where the cap check lives (next to `send_problem`/`channel_ready` in `messaging/service.py` is the natural place).
- Tests: shared fallback used only without a verified own domain; own domain wins; the cap holds the 201st email;
  the slug rules; the page line; the admin command with the fake AWS.

## Rollout
Back up, then deploy, then run the admin command, add the DNS records, verify, and set `--shared-domain`. Each step
only with the owner's OK. Until `shared_domain` is set, nothing changes on live.
