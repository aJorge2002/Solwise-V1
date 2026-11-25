# Prompt: take Solwise from "built" to "lucrative"

Paste everything below the line into a new Claude Code session opened in `C:\Users\ajorg\Solwise V4`.

---

You are continuing work on **Solwise** (the code is still named Gambit), a Flask app in this folder. Solwise has two halves:
(1) business analytics for small business owners (upload P&L and sales exports, checked findings, dashboard, report chat,
plans and tasks), and (2) an agency operating system built to replace GoHighLevel (GHL): CRM and client accounts,
phone/text/email with one inbox (Twilio, Amazon SES), booking on the one Solwise calendar, forms, website chat, pipelines
and automations (reminders, review requests), Retell AI receptionist call data, results reports, invoices and retainers
through each agency's own Stripe, and a business owner's phone app at `/app`. Everything is committed on branch
`feat/sol-everywhere-dashboard` (last commit `25164ea`) and pushed. The full suite passes (5,479 tests).

**Your goal:** close every gap between this version and a version that agencies pay for every month, that keeps
working without the founder, and that is worth real money as a business. "Lucrative" means: (a) the owner's own agency
runs every client on it live, (b) other agencies can sign up, set up, pay and get value without the founder's help,
(c) it is reliable and safe enough that agencies trust their clients' customers to it, and (d) it has a clear reason to
choose it over GHL.

## Read first (do not re-explore what these already say)

1. `CLAUDE.md`, then `docs/brain/00 Overview.md`, `01 Architecture Rules.md`, `02 Decisions.md`, `03 Status.md`.
2. The designs: `docs/superpowers/specs/2026-11-22-crm-foundation-design.md`, `2026-11-22-messaging-design.md`,
   `2026-11-23-capture-design.md`, `2026-11-23-automations-design.md`, `2026-11-23-results-design.md`,
   `2026-11-23-money-design.md`.
3. Every ledger in `.superpowers/sdd/*/progress.md` (git-ignored, on this computer): every `Ruling:` line is a decision
   made on the owner's behalf, and every `minor (deferred)` line is a known gap. Read them all.
4. `docs/deploy-lightsail.md` (the server, and every live setup step).

## How to work (the owner's rules; follow exactly)

- Use the superpowers skills: brainstorming before each new piece of work (the owner may answer "whatever you deem best";
  then write your calls into the design as yours), writing-plans, then executing-plans with test-driven development
  (a failing test first for every change), an independent review on the most capable model at the end of each phase,
  one fix pass, full suite green.
- Keep a ledger per plan. Every decision you make for the owner is a `Ruling:` line with what it costs if wrong.
- **Never commit or push without asking the owner.** Never deploy to solwise.org without asking.
- Tests only in pytest with fakes; never run app or store code outside pytest except the owner's own local server
  (the real data folder is `%LOCALAPPDATA%\Gambit`).
- The owner is in California: USD, US-West regions. Plain words in the product, less text and more direction, no dashes
  in page copy. End every reply with a short progress checklist.
- Ask the owner one question at a time, only when the answer changes what gets built. Batch the "owner decisions" below
  into one message at the start of the phase that needs them, each with options and your recommendation.
- Before overwriting any file, check it does not already exist (a previous session overwrote `static/app.css` by
  mistake). Long shell heredocs with backslashes break on this machine: write scripts with the file tools.

## The gaps, in the order that earns money soonest

### Phase 1. Go live and prove it on the owner's own clients (nothing else matters until this works)

1. Walk the owner through the live setup outside Solwise (Twilio upgrade + Trust Hub primary profile; Amazon SES
   production access in us-west-2, domain verification, the reply domain, S3 bucket, the two SNS topics, the `solwise`
   configuration set, the IAM user; Google OAuth redirect `/connect/google/callback`; Retell webhook; the agency's Stripe
   webhook) and the `set-messaging`, `set-retell`, `set-stripe` commands, one step at a time, checking each.
2. Verify against the real providers every request shape that was written from memory and fix what is wrong, with a
   contract test for each: Twilio A2P brand/campaign/Trust Hub, sole proprietor flow, port-in and its document upload,
   media and recording redirects, Twimlets fallback; SES v2 raw send with the configuration set; SNS signatures and the
   event payload shapes (bounce, complaint, inbound); Retell's webhook signature and payload; Stripe Checkout,
   subscriptions and webhooks. Record the real Twilio and SES prices and correct the usage estimates.
3. Deploy to solwise.org (owner approves the commit), with a tested backup restore, an uptime monitor on `/healthz`, and
   error alerts that reach the owner.
4. Run the owner's real free week for one client end to end (missed call to Retell, text-back, booking, form, review
   request, Day-7 results report, first invoice paid by card). Fix everything that breaks. Turn the results into a
   one-page case study (numbers from the results report).

### Phase 2. Close the known defects

Fix every `minor (deferred)` line in every ledger, each with a failing test first. Known at the time of writing:
- Messaging: heartbeat alert email never fires; SMS consent can be set to "unknown" after STOP by a crafted post; alerts
  and health counts are not split by agency; email back-fill lists the whole bucket each run and stops on one bad
  object; Twilio lists read one page only; SNS certificate fetches are not cached on failure; an email subject with a
  newline fails as "uncertain"; one client's error stops status polling for the others; a number's monthly fee counts
  only in the month bought; unmatched emails cannot be opened or assigned and sender matching ignores SPF/DKIM;
  `email_domains.add` wording across agencies; quiet hours never use the caller's own time zone.
- Capture and automations: a second reschedule confirmation is deduplicated; `ai_calls` lookup not scoped by agency;
  `/connect/<token>` is frameable and errors without a key; chat has no time token and polls take a write lock; form and
  missed-call automation hooks are not wrapped in try; booking pages do not name the time zone; staff can email the
  results report; staff cannot run an automation for a list; no limit on Stripe sessions from `/pay/*`; two retainer
  checkouts can make two subscriptions; a reminder queued for the morning still goes after an overnight cancel; odd
  formatting of the `money = {...}` statement in `app.py`.
- Project 1: open redirect via a form's `back` after an error; huge `?page=` gives a 500; editing a contact to a
  duplicate email shows no link; contact search puts text in the URL; the approvals page shows only action and count;
  no page to edit an agent's permissions or a template; the activity log shows raw user ids; the flaky
  `test_store_first_run_race`.
- Retell keeps its own copy of transcripts after a contact is deleted: delete through Retell's API or tell the agency.

### Phase 3. Make it sellable to other agencies (self-serve SaaS)

1. Agency self sign-up and onboarding: create an agency from the website, a first-run checklist (connect phone, email,
   Stripe, Google, Retell; add the first client; import contacts), and setup pages for everything that is a command
   today (`set-messaging`, `set-stripe`, `set-retell`, members and roles, agents, client limits, templates).
2. Billing agencies for Solwise itself: plans (owner decides prices), per-client or per-seat pricing, usage passed
   through with margin, trials, dunning, cancellation, invoices; reuse `billing/` (Solwise's own Stripe).
3. Connecting payments the GHL way: consider Stripe Connect instead of raw agency keys (owner decision).
4. Twilio for agencies who do not have their own account: optional "Solwise-managed" phone service under Solwise's
   Twilio with rebilling (owner decision; compliance responsibilities change).
5. White label: the agency's logo, colors, custom domain for booking, forms, pay pages and the phone app, emails from the
   agency's domain, the agency's name everywhere the client and customers see.
6. Templates ("snapshots"): save a client's setup (pipeline stages, automations, forms, booking types, review message,
   checklist) and apply it to a new client in one press; ship vertical templates (home services first: plumbing, HVAC,
   electrical, cleaning).
7. Data import from GHL (contacts, tags, custom fields, pipelines, notes) so agencies can switch in an afternoon.
8. Legal and trust: terms, privacy policy, data processing agreement, acceptable use (texting rules), subprocessor list,
   a status page.

### Phase 4. Reach feature parity where agencies expect it

Prioritize with the owner; for each, brainstorm, design, plan, build, review.
1. Social inboxes: Facebook, Instagram and Google Business messages (start the Meta and Google app approvals on day one;
   they take weeks), then WhatsApp.
2. A visual automation builder (any trigger, any steps, branches with if/else, wait until a date, goals), more triggers
   (tag added, field changed, date or birthday, no reply for N days, invoice paid or overdue, appointment reminder
   relative times), and an "AI step" that drafts a reply for a member to approve.
3. Email marketing: newsletters and campaigns with a simple builder, lists and segments, unsubscribe handling, sending
   limits and warm up, open and click tracking (owner decides privacy stance).
4. Reputation: read and answer Google reviews (Google Business Profile API approval), review widgets for websites,
   alerts on low ratings.
5. Calendars: round robin, collective and group bookings, buffers per person, holidays, Outlook/Microsoft 365 sync,
   payment or deposit at booking.
6. Phone: call tracking numbers per marketing source, a simple phone menu (IVR), voicemail drop, click to call from
   the inbox and the phone app with call recording consent.
7. Estimates and proposals with e-signature, text-to-pay links, payment plans, refunds from Solwise.
8. Phone app: push notifications for new messages and bookings. Solwise's security rule (2026-10-15) forbids service
   workers and notification prompts; ask the owner whether to allow a narrow exception for `/app` or to wrap the app
   in a native shell (Capacitor) for the app stores.
9. Websites and funnels: decide with the owner whether to build a page builder or integrate (Netlify sites the agency
   already builds); at minimum, landing pages with forms and booking embedded.
10. Integrations: a public REST API with keys and scopes, outgoing webhooks, Zapier/Make app, QuickBooks and Xero sync.

### Phase 5. Make it the obvious choice over GHL (the moat)

1. Connect the two halves: tie the agency's marketing to the client's money. Attribution from source to call, booking,
   job done and paid invoice; the results report shows revenue won and return on the retainer, using the client's own
   books (the analytics half already reads P&L and sales exports).
2. AI that does the work with approval (agents and approvals already exist): an AI inbox assistant that drafts replies,
   books appointments and follows up, always within the consent rules, with the member approving what it cannot do
   alone.
3. Compliance as a feature: a texting compliance dashboard (A2P status, opt-in evidence, STOP log, quiet hours),
   exportable proof for a dispute.
4. The client's own view: a client portal and the phone app showing results in plain words every week.

### Phase 6. Reliability, scale and security for paying customers

1. Database and processes: move from one SQLite file and one process to Postgres (or decide and document why not),
   a proper background job queue, more than one web process, and the worker lease working across them.
2. Observability: structured logs without customer data, error tracking, metrics (queue depth, webhook failures, send
   rates), alerts to the owner.
3. Security: an outside penetration test, two-factor sign-in for members, session management, rate limits on every
   public endpoint, secret rotation, least-privilege IAM, a dependency and container update routine, and a written
   incident plan.
4. Privacy: a contact's data export and deletion on request (CCPA), retention settings per agency, an audit log
   members can read.
5. Engineering: GitHub Actions running the full suite and linters on every push, a staging environment that mirrors
   production, database migrations that can roll back, load tests for the inbox and webhooks.
6. Navigation and UX: the client tab row has about 15 tabs; regroup it (for example Inbox, Contacts, Calendar,
   Marketing, Money, Results, Settings), add empty states with one clear next step, check every member page at phone
   width, and run an accessibility check.

### Phase 7. Go to market

1. A product page for agencies (separate from the owner-facing analytics site), pricing, a demo account with sample
   data, a 14-day trial, onboarding emails, a help center with short how-to pages, and support (email and chat).
2. Sales: use the Outreach tab to find agencies, the case studies from Phase 1, a referral program for agencies, and
   partner pricing for the first 10 agencies.
3. Metrics the owner watches weekly: agencies signed up, activated (first client live), paying, monthly recurring
   revenue, churn, support load, messages sent, and usage margin.

## Owner decisions to collect (ask at the start of the phase that needs them)

Prices and plans for agencies; Stripe Connect or keys; Solwise-managed Twilio or each agency's own; white label depth
(custom domains, branded app); whether to allow push notifications (exception to the security rule) or ship a native
app; Postgres move and hosting budget; which GHL features to skip (websites, courses, memberships); email marketing
tracking stance; legal documents (lawyer review); support hours.

## What done looks like

The owner's agency runs every client on Solwise live; at least three outside agencies pay monthly without the founder
setting them up; the suite and CI are green; an outside security test found nothing serious open; the brain notes,
decisions and deploy guide describe the system as it is; and `03 Status.md` lists what is next.
