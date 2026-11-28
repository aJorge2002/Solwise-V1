# Before handing Solwise to a client (checklist, 2026-11-26)

What must be true before a paying business uses Solwise through your agency. Each line says who does it.

## Once, for the agency (you)

- [x] Google sign-in open to any Google account (done 2026-11-28 in Google Cloud project `solwise-515619`, as
      adrian@solwise.org): Audience External and In production; Branding name Solwise, solwise.org with /privacy and
      /terms, logo `docs/handoff/google-oauth-logo-120.png`, branding verified and published. Search Console verifies
      solwise.org through Cloudflare DNS: keep that TXT record. Adding Calendar or Gmail scopes needs Google's app review.
- [ ] Run one lead search signed in (Leads: your service, Contractors and trades, a ZIP) and read three lead cards end to
      end: the research brief, the email, the call opener, the text, the audit link. Fix your sender facts if the emails
      sound off (Leads, About you).
- [ ] Connect Gmail on Leads (Send from) and send one real first email to yourself; open its audit link.
- [ ] Stripe: connect your Stripe account (Money) and pay a $1 invoice to yourself to prove card payments and the
      webhook. Then refund it in Stripe (Today's "Paid to you" keeps the $1: refunds happen in Stripe).
- [ ] Brand: logo, colour, name (Set up, Brand); optional custom domain.
- [ ] Twilio (paid account and A2P registration) if the client needs texting, missed call text back or the AI
      receptionist. Registration takes 2 to 3 weeks; until then email, booking, forms and the phone app still work.

## For each new client (you, about 30 minutes, guided by the client's Set up page)

- [ ] Won, make them a client from their lead card (with their monthly price, so the pay link is ready), or Add a client.
- [ ] Send them the pay link from their Money page and wait for the first payment (it shows as Paid on their Money page).
- [ ] Set up: email domain (so emails come from their business), a bookable person and one booking type, one form,
      website chat if they want it.
- [ ] Sol answers: start in Suggest mode (every reply waits for approval).
- [ ] AI agents: start one from a template with "A person approves each message" ticked (the default).
- [ ] Give the owner the phone app (Details and phone app, Give access; owners and admins): they approve drafts, see messages and jobs there.
- [ ] Results: set where the monthly report goes (Results, Where it goes) and tick "Send last month's report on the 1st".
- [ ] Moving from GoHighLevel: Bring in a list with their GoHighLevel contacts export, as it is.

## What the client sees, and what they do not

- They see: the phone app (Home: Okay to send?, New messages, Today; Messages; Jobs), their booking, form, chat and pay
  pages, and the monthly results email, which lists "What we did for you" whenever there was something to count.
- They do not see: the agency pages, other clients, Leads, costs or rebilling markup.

## Known limits to tell the client

- Texting, missed call text back and the AI receptionist need Twilio live.
- Follow ups and AI drafts never send by themselves unless you switch an agent to "sends by itself".
- Replies to outreach emails are not detected automatically yet: press "They replied" on Leads.

## Checked by tests (no live accounts)

`tests/test_client_journey.py` walks one client from first message to paid and reported; every release ran the full
suite (6,950 plus tests) and a health check on solwise.org. Nothing above has been run with live accounts yet.
