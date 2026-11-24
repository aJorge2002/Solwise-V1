# One client's free week: runbook

What you do, what the client does, and what to check in Solwise, day by day. The same week runs in the tests every
time the suite runs (`tests/test_free_week_rehearsal.py`), so if a step below fails live, it is the live setup or a
provider, not the order of steps.

## Before day 0 (once, for the agency)

- [ ] Email is live (`set-email.sh`, SNS subscriptions, `GAMBIT_MESSAGING_MODE=live`), test email received.
- [ ] Twilio upgraded, your primary Trust Hub profile approved (texting registrations wait for it).
- [ ] Retell account, its API key stored (`set-retell`), one agent with the client's script.
- [ ] Your agency's Stripe keys stored (`set-stripe`), webhook added with these events: `checkout.session.completed`,
      `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`, `invoice.paid`,
      `customer.subscription.deleted`.
- [ ] UptimeRobot on `https://solwise.org/healthz`; `GAMBIT_ERROR_ALERTS_AGENCY=1` in `.env`.

## Day 0: set up the client (about 1 hour, with the client on the phone)

1. **Clients, Add client.** Name, address, the owner's email.
2. **Messaging:** buy a local number. Routing: forwarding, the business's own phone, ring 20 seconds, the Retell number.
   Ask the client to forward missed calls to the new number, then press **Test forwarding**.
3. **Texting registration:** send it now. Carriers take days. Until it is approved, the text back is skipped (calls
   still reach Retell and are logged).
4. **Email domain:** add the client's domain and send the client the DNS records. Until it is verified, emails come
   from your sending address.
5. **Booking:** add each person who does estimates with their hours, and one type ("Free estimate", 60 minutes).
   Send the client the booking link for their website and Google profile.
6. **Forms:** add a quote form (name, email, phone). Put its link or embed on the client's site.
7. **Automations:** turn on "Reply to every quote request", "Appointment reminders" and "Review request after every
   job". Under reviews, paste the client's Google review link.
8. **Results:** summary emails and the report email go to the client owner's address.
9. **Check:** call the client's line from your own phone and let it ring out. In Solwise, the call shows on the
   client's Calls page, and Retell picks up.

## Days 1 to 6: check once a day (5 minutes)

- **Calls:** every missed call shows as missed or Retell, and has a contact.
- **Conversations:** text backs and replies are there; nothing stuck as "failed".
- **Clients, Health:** worker running, no failed sends. An alert email means something needs you today.
- **Appointments:** each finished job is marked **completed** (that is what sends the review request two hours later).
- Ask the client one question: "Did anything come through that Solwise did not show?"

## Day 7: results and the first invoice

1. **Results:** build the report for days 1 to 7. Check the numbers against what the client saw. Press email to send it.
2. **Invoice:** add the first month (for example "Missed call text back and booking, $497"), send it. The client pays
   on the card page; Solwise marks it paid when Stripe tells it. Or start a monthly retainer the same way.
3. **Case study:** write one page from the report: calls caught, texts sent, bookings, reviews asked, money won.

## If something breaks

- Write down the time and the page. The server log has the details: `sudo docker compose logs --tail 200 app`.
- Nothing is lost when a provider is down: messages wait in the outbox and email that arrived waits in the bucket.
