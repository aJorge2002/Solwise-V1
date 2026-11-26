# UI revamp phase 3d: Money (short plan)

Spec: `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` 8.9, 10 (invoice and void confirms), 13, 14, 15 (paths 5a,
5b), 16 (row 3d). Branch `ui-revamp/phase3` after 3c (`ac16b66`). Same owner rules as 3b and 3c. The Add a client
redirect to `agency_setup` (8.9, last bullet) already exists (phase 2) and stays.

## Task 3d.1: `op=invoice_send`
- In `agency_billing`: requires `to_email` (else "Add the email to send it to.") and a total above $0 from
  `lines_from_form` (else "Add an amount."); a refusal creates nothing and renders the page (200) with what was typed.
  Then `billing.create_invoice` with the `op=invoice` fields and a redirect to `agency_invoice` with `confirm=send`.

## Task 3d.2: billing page
- Cards: "Send an invoice" (For, To (email), Due date, line 1 What, How many, Price each in USD; lines 2 to 8 inside
  "More lines"; "Send now" and "Save as draft"), "Waiting to be paid" (draft and sent rows), "Paid" (paid rows, then
  Payments), `<details id="retainers">` "Monthly retainers" (list, pay links, `op=retainer` form). Enter books nothing:
  a disabled default button first (3b and 3c lesson).

## Task 3d.3: invoice page
- Confirm panel when `confirm=send` and the invoice is draft or sent with an address and a total above $0: "Send $249.00
  to ann@x.example?" (sent: "Send invoice 1001 again to ann@x.example?"), "Yes, send" (`op=send`), "Not now" (a link
  to the page with `notice=draft`, which shows "Saved as a draft. Send it when you are ready." once). Otherwise "Send".
  "Mark as paid" (`op=paid`, `how`), "Change it" (`op=save`, `op=usage`, drafts), Void as a confirm ("Void invoice 1001?
  It can no longer be paid." / "Yes, void"). Main choices 4.

## Task 3d.4: agency Money page
- Three numbers ("Owed to you", "Paid this month", "Monthly recurring") and the clients as rows to `agency_billing`.

## Task 3d.5: the end
- MIGRATED and legacy-free scans; paths 5a (Money › Send now › Yes, send: 3) and 5b; screens; full suite; one review;
  one fix pass; full suite; status line; owner OK.
