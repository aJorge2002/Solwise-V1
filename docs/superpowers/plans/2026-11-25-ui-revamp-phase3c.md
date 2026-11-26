# UI revamp phase 3c: Customers (short plan)

Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` sections 8.8, 8.12, 10 (Email a list, `campaigns.stop`),
13, 14, 15 (paths 3a, 3b), 16 (row 3c). Branch `ui-revamp/phase3`, after 3b. Ledger:
`.superpowers/sdd/2026-11-25-ui-revamp-phase3/progress.md`. Same owner rules as 3b (TDD, no new dependency, every
route, endpoint name, permission, field and `op` kept; R20 for old copy in tests outside the revamp).

## Task 3c.1: `campaigns.stop` and the send state

- `campaigns.stop(crm, actor, agency_id, client_id, workflow_id)` exactly as spec 10: `workflow.manage`; the workflow
  must be a page send of this client (list trigger, `Email: ` name, one email step) else `NotFound`; one transaction:
  turn it off and stop active runs (the `update_workflow` SQL), `engine._drop_queued` per run, return
  `{"stopped": n, "gone": m}`.
- `past_sends` gains `state`: "Sending", "Waiting for the morning" (a queued row of its runs with `send_after` 60 seconds
  or more away) or "Done", and `waiting` (true while any part waits: an active run or a queued row).
- Tests: `tests/test_ui_customers.py` (stop counts, refused for a non page send and another client, staff without
  `workflow.manage` refused, the worker and stop never both win a row).

## Task 3c.2: Email a list page

- Tag choice as links `?tag=<id>` (a `ui-filters` row); with a tag, the form shows the count and a confirm
  disclosure "Email 42 people with the tag Past customers now?" and the button "Yes, send to 42" (posts `tag_id`).
- Past sends as a `ui-list` with the state words; while waiting, a "Stop sending" form (`op=stop`, `workflow`).
- Notices: spec 10 ("Stopped. 12 emails did not go. 30 had already gone." or "Nothing was waiting. All of it had
  gone."). Send keeps its notice and redirect (existing tests).

## Task 3c.3: Customers page (`contacts.html`)

- Spec 8.8 table and copy: "Add a customer" form at the top; Find form (`op=search`, `q`, button "Find", and inside
  `<details>` "More ways to find": Tag, Consent, Archived too, button "Filter"); "Show everyone"; the list as rows with
  checkboxes, the bulk form inside `<details>` "Change the ticked ones"; pager; More `<details>` (Export CSV for owners
  and admins, links "Bring in a list" and "Tags and fields"). Heading "184 people". Empty "No one yet. Add your first
  customer." Main choices 4.

## Task 3c.4: Contact page (`contact.html`)

- Five cards: Details (Tags and custom fields in `<details>` "Tags and more", button "Save"); Book a time (link button
  to `agency_book?contact=<id>`, capture on and `appointment.update`; `agency_book` fills name, phone and email from
  the contact); Write to them (messaging on: link to the conversation and "Messages and calls"); Notes; More
  `<details>` (Consent, Deals, History, Archive or Restore with confirm, Delete for good for owners and admins).
- Page test: each action and `op` present for an owner.

## Task 3c.5: Import, Tags and fields, Deals

- `import.html`, `settings.html`, `pipeline.html` restyled with `ui-` classes; same forms, fields and ops.

## Task 3c.6: the end

- MIGRATED and the legacy-free scan grow by the restyled templates; paths 3a and 3b (Home and Today) keep their counts;
  screens; full suite; one review; one fix pass; full suite; status line; owner OK.
