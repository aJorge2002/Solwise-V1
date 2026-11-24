# One client's free week: runbook (email only, while Twilio waits)

What you do, what the client does, and what to check in Solwise, day by day. Phones are off until Twilio is upgraded
(owner, 2026-11-23), so this week is booking, quote replies, review requests, the results report and the first invoice.
The full week, phones included, runs in the tests every time (`tests/test_free_week_rehearsal.py`).

**The pitch:** "For one week, every booking gets an email reminder, and every quote request and finished job is followed up by email automatically,
and on day 7 you get a report of what came in. If it is worth it, it is $X a month."

## Before day 0 (once, for the agency)

- [x] Email live (2026-11-23): Solwise sends from alerts@solwise.org, Amazon notices confirmed.
- [x] UptimeRobot on `https://solwise.org/healthz`; error page alerts on.
- [ ] Your agency's Stripe keys stored (`set-stripe`), webhook added with these events: `checkout.session.completed`,
      `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`, `invoice.paid`,
      `customer.subscription.deleted`. Stripe costs nothing until a client pays.

## Choosing the client

Pick a business that **owns its own website domain** (for example valleyplumbing.com) and can add DNS records, or has
someone who can. Emails to their customers go out only from the client's own verified domain. A business that only
uses a Gmail address cannot have customer emails sent this week (a domain costs about $12 a year).
Good fits: they get quote requests or bookings every week, and they have a Google review link.

## Day 0: set up the client (about 45 minutes, with the client on the phone)

1. **Clients, Add client.** Name, postal address (it goes in every email's footer, the law requires it), owner's email.
2. **Email domain first:** add the client's domain and send them the DNS records. Nothing goes to their customers until
   Solwise shows it as **verified** (usually minutes to an hour after the records are added).
3. **Booking:** add each person who does estimates with their hours, and one type ("Free estimate", 60 minutes).
   Send the client the booking link for their website and Google profile.
4. **Forms:** add a quote form (name, email, phone). Put its link or embed on the client's site.
5. **Automations:** turn on "Reply to every quote request", "Appointment reminders by email" (24 hours and 2 hours
   before) and "Review request after every job". Under reviews, paste the client's Google review link. Leave
   "Appointment reminders" (the texting one) off until Twilio.
6. **Results:** the report email goes to the client owner's address.
7. **Check:** book a test appointment and fill in the form yourself with your own email. You get the booking
   confirmation and the quote reply. Then cancel the test booking.

## Days 1 to 6: check once a day (5 minutes)

- **Conversations:** quote replies went out; customer replies show up here.
- **Appointments:** each finished job is marked **completed** (that sends the review request by email two hours later).
- **Clients, Health:** no failed sends. An alert email from Solwise means something needs you today.
- Ask the client: "Did anything come in that Solwise did not show?"

## Day 7: results and the first invoice

1. **Results:** build the report for days 1 to 7, check the numbers with the client, press email to send it.
2. **Invoice:** add the first month and send it; the client pays by card and Solwise marks it paid. Or start a monthly
   retainer. Part of the first payment pays for Twilio (about $20 to upgrade, plus the texting registration).
3. **Case study:** one page from the report: bookings, quote requests answered, reviews asked for, money won.

## After Twilio (month two)

Add the phone parts: buy the client's number, forwarding to their phone, the texting registration (carriers take days),
missed call text back, text reminders, then Retell for the AI receptionist. The deploy guide's "Email and phone
service" section has the steps.

## If something breaks

- Write down the time and the page. The server log has the details: `sudo docker compose logs --tail 200 app`.
- Nothing is lost when Amazon is slow: emails wait in the outbox and incoming mail waits in the bucket.
