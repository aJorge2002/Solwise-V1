# Stage 7: monthly results that sell the renewal (2026-11-27)

Source: `docs/handoff/2026-11-27-overnight-everything.md`, Stage 7. Built inline, test first, one review.

## Data (crm.db v16, one new table)
`results_drafts (id, agency_id, client_id REFERENCES client_accounts ON DELETE CASCADE, month 'YYYY-MM', start, end,
numbers JSON, status 'ready' | 'sent', created_at, sent_at, sent_to, sent_by, UNIQUE (client_id, month))`.

## Drafting (`gambit.results.drafts.draft_due`, a worker job beside the existing monthly report)
- On days 1 to 7 of a month (catching up if the server was down on the 1st), one draft per active, non sample client
  for the month before, from the numbers the report already counts (leads, replies, bookings, payments, agent
  messages and the rest of `report._numbers`). The unique key makes a second run a no op. Outside days 1 to 7, nothing.
- Drafting never sends. The existing per client "email it monthly" setting is unchanged (the owner's choice per client).

## Client reports page (endpoint `agency_results`, GET `/agency/results`)
- Owners and admins (`messaging.setup`, as the report's own send). Drafts of the member's visible clients, newest month
  first: business, month, three headline numbers, "Ready to send" or "Sent to ... on ...", Open (the report page for
  that month) and Send to the client.
- Sidebar: "Client reports" for owners and admins (not "Your results", which is the workspace).

## Send to the client (endpoint `agency_results_send`, POST `/agency/results/<id>/send`)
- Only on the member's press. To the client's login email (a client member with access to that business), else the
  report address in the report settings, else refused with what to do. Through `notify.queue_notice` (the existing
  messaging path; the fake outbox in tests). The email carries the numbers and a link to the client's app. Marks the
  draft sent (who, when, to whom); a second press says it was already sent. One activity line.

## Agency tiers
`agency_results` and `agency_results_send` are the "results" feature.

## Done when
A clock driven test drafts on the 1st once, never twice, never outside days 1 to 7, and never sends without a press;
scoping (another agency, limited staff, staff role) and the send path are tested.
