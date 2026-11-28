# Google app verification (Gmail send, Calendar events), started 2026-11-28

Why: clients who press Connect Gmail or Connect Google Calendar see "Google hasn't verified this app". Until Google
approves the two sensitive scopes, they must press Advanced, then "Go to solwise.org (unsafe)" (counts toward a
100-user lifetime cap). Neither scope is restricted, so no paid security assessment.

## Done (Google Cloud project `solwise-515619`, as adrian@solwise.org)

- Audience External, In production. Branding verified and published (name, logo, solwise.org, /privacy, /terms).
- Data Access: non-sensitive `openid`, `userinfo.email`; sensitive `gmail.send`, `calendar.events`; justification
  saved (958 of 1000 characters). One OAuth client: "Solwise web".
- Privacy page: "Google user data" section with the Limited Use statement (must be live on solwise.org before submitting).

## Left (owner)

1. Deploy the privacy page change and check https://solwise.org/privacy shows "Google user data".
2. Record the demo video (below), upload to YouTube as **Unlisted**.
3. Google Auth Platform, Data Access: paste the YouTube link, Save.
4. Verification Center: submit. Answer Google's emails to adrian@solwise.org (usually within a few days; review 1 to 3 weeks).

## Demo video script (3 to 5 minutes, English, screen recording, no sound needed)

Use a Google account that has not connected Solwise before (or remove Solwise first at
myaccount.google.com/permissions) so the consent screen appears.

1. Open https://solwise.org, sign in. Say or caption: "Solwise, a CRM for agencies and local businesses."
2. **Gmail:** go to Leads, Send from, press Connect Gmail.
   - On Google's screen, click the address bar and **show the full URL so `client_id=755918232167-...` is readable**.
   - Show the unverified warning (expected), Advanced, Go to solwise.org.
   - Show the consent screen with "Send email on your behalf", press Continue.
   - Back in Solwise, open a lead's drafted email, press Send to your own address. Open that Gmail inbox and show the email arrived.
   - Caption: "Solwise only sends emails the user approves. It never reads the mailbox."
3. **Calendar:** go to the Workspace calendar, press Connect Google Calendar.
   - Show the URL with `client_id` again, then the consent screen with "View and edit events on all your calendars", Continue.
   - Show the user's Google events appearing beside bookings (busy times, no invitees).
   - Make a booking, press Also add to Google, open Google Calendar and show the event. Then open the event in Solwise, press Remove from Google Calendar,
     and show it gone from Google.
4. **Disconnect:** press Disconnect for Gmail and Calendar in Solwise; show myaccount.google.com/permissions no longer lists Solwise.

Tips: one continuous recording is fine; blur nothing on the Google screens (the reviewer must see the app name,
scopes and client ID); keep other people's data out of frame.
