# Project 5: Pipelines, automations, reviews and reminders (design)

Date: 2026-11-23. Owner's direction (2026-11-22): reviews (old project 3) fold into this project ("review request after
every job" and the one-off review blast); "finish all the projects ... whatever you deem best ... do not stop to ask".
Builds on projects 1 (CRM), 2 (messaging) and 4 (capture). The builder's calls are marked *(call)*.

## Why

The agency's "Never lose a lead" phase sells follow-up that happens without anyone remembering it: an instant reply to a
quote request, a follow-up when the quote goes quiet, appointment reminders, a review request after every job, a note
when someone misses an appointment. And the agency needs to see deals move from new lead to won. This project makes
both run inside Solwise, so the retainer has something concrete to keep running.

## Decisions

1. **Pipelines.** Each client has pipelines (one made on first use: "Sales" with New lead, Contacted, Quote sent, Won,
   Lost). A stage is open, won or lost. A deal ("opportunity") is a contact, a title, a value in dollars, a stage and a
   member who owns it. Moving a deal logs activity and can start automations. The pipeline page is a board: one column per
   stage, a card per deal, moved with a small "Move to" control *(call: no drag and drop; works on phones and keyboards)*.
2. **Automations** ("workflows"). Per client: a trigger and a list of steps.
   - Triggers *(call)*: a form is sent (any or one form), an appointment is booked, an appointment is done, a customer did
     not show, a call was missed, a deal moved to a stage, a deal was won, and "run it for a list" (picked contacts or a
     tag). Tag triggers are left for later *(call: tags change in many places; the list run covers the blast)*.
   - Steps: send a text, send an email, wait (minutes, hours or days), wait until some hours before the appointment, add
     a tag, remove a tag, move the deal to a stage, ask for a review, and stop if the customer replied.
   - Messages use `{first_name}`, `{business}`, `{review_link}`, `{booking_link}`, `{appointment_time}`.
3. **Ready-made automations** (one press each): "Reply to every quote request", "Follow up a quiet quote", "Appointment
   reminders" (24 hours and 2 hours before), "Review request after every job", "We missed you" (no show, with the booking
   link), "Review request to a list" (the blast).
4. **Rules every send follows** (same as project 2, never weaker): checked when queued and again when sent; texts start
   only with opted in contacts, unless the customer reached out first (a form, a booking, a call, a text); emails to
   opted in or unknown; never opted out or undeliverable; automatic sends wait for 8 am to 9 pm customer time. A step
   that may not send is skipped and noted; the run goes on *(call: a reminder email still goes when texts are not allowed)*.
5. **One run per contact per automation at a time.** A contact already in an automation is not entered again until that
   run ends. Deleting the contact ends its runs (cascade). Turning an automation off stops its waiting runs.
6. **Reviews.** Each client has a review link (their Google review page). "Ask for a review" sends the client's review
   message with that link by text when allowed, else by email. Without a review link the step is skipped and noted.
7. **Where it runs.** Due steps run in the messaging worker every few seconds; automations therefore need messaging on
   (demo or live) *(call)*. Entering a run happens at once when the trigger fires.
8. **Agents.** New actions: `pipeline.update` (members and allowed agents), `workflow.manage` (owner and admin, never
   agents), `workflow.enroll` (owner, admin and staff; agents only if allowed, and more than 25 contacts waits for
   approval, project 1's rule).

## Data (crm.db v4, additive)

`pipelines`, `pipeline_stages`, `opportunities`, `workflows`, `workflow_runs`, `review_settings`.

## Pages

- `/agency/c/<client>/pipeline`: the board, add a deal, move, win, lose.
- `/agency/c/<client>/automations`: the client's automations, ready-made ones to add, the review link and message;
  `/agency/c/<client>/automations/<id>`: steps, on or off, "run it for a list", recent runs.
- The contact page shows the contact's deals and running automations.

## Anti-goals

- An automation texts or emails someone who opted out, or sends at night.
- A contact gets the same automation twice at once, or a reminder for a cancelled appointment.
- An automation of one client touches another client's contacts.

## Left to the builder

Step limits (20 per automation), the wait limits (up to 90 days), page layout, run history length.
