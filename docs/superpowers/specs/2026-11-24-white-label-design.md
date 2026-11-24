# White label and resale (2026-11-24)

Owner: "white label (end-to-end)". An agency sells Solwise to its clients as its own product and earns on it. Calls
made for the owner are `Ruling:` lines in `.superpowers/sdd/2026-11-24-white-label/progress.md`. Built in two parts on
branch `feat/white-label`; crm.db v10.

## Part 1. Brand
- Agency brand settings (owner/admin, agency Settings): display name, logo (PNG, JPEG or WebP only, 200 KB at most,
  checked by its bytes, stored in crm.db, served at `/brand/<agency_id>/logo` with a cache header; never SVG), accent
  colour (hex; refused unless it reads well on white), support email, and "Show Powered by Solwise" (on by default).
- Where it shows: every page a client's customer sees (booking, manage booking, forms, chat window, pay pages,
  calendar connect page), the client phone app and its sign in, emails Solwise sends to client users (invites,
  reports). The "Report abuse" link always stays (abuse controls).
- Custom domain (agency): the agency types `app.agency.com`; Solwise shows the DNS line (CNAME to solwise.org) and
  marks it "waiting for Solwise to connect it". Solwise serves pages for that host with that agency's brand (login,
  client app, public pages), and only for hosts in the table with status connected. Connecting the hostname at
  Cloudflare is the Solwise owner's step (a command or page for the platform owner marks it connected). Host header
  is trusted only for hosts in the table; links in emails use the agency domain when connected.

## Part 2. Earn on it
- Rebilling: per agency markup per usage kind (texts, calls, AI, email), 0 to 300 percent, with a per client
  override. "Draft usage invoices for last month" makes one invoice per client from the `usage` table at cost plus
  markup, through the agency's own Stripe invoices; drafts are never sent without a member pressing Send (an optional
  "send them by themselves on the 2nd" switch, off by default).
- Plans: the agency makes plans (name, monthly price, short description, an account template, active). Each plan has
  a public sign up page `/join/<agency slug>/<plan slug>` (agency brand): business name, owner name, email, phone.
  It goes to the agency's Stripe checkout for a monthly retainer; only when Stripe says it is paid does Solwise
  create the client, apply the plan's template, record the retainer, and email the business owner an invite to the
  client app. Nothing is created for an unpaid sign up. Rate limited; needs the agency's Stripe set up; new agency
  limits apply.

## Not in this part
Reselling Solwise seats to other agencies (Solwise's own billing); a marketplace of templates.
