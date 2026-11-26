# UI revamp phase 4: the client phone app (plan and ledger, 2026-11-26, overnight)

Spec `docs/superpowers/specs/2026-11-24-ui-revamp-design.md` sections 4.7, 8.13, 9, 12 (path 8), 16 (phase 4 row).
Branch `ui-revamp/phase4` from `main`.

## Tasks (TDD)

1. `crm/access.py`: `draft.decide` in `ACTIONS`, `AGENT_NEVER` and `ROLE_ACTIONS["client"]` (staff unchanged,
   `AGENT_CHOICES` unchanged).
2. `messaging/drafts.py`: `require_client_rule`, `for_app`, `stored_text`.
3. Hooks: `ai_replies._may_send` and `agents._may_send` return the `Principal`; `send_suggestion`, `dismiss`,
   `send_draft`, `skip_draft` call the rule right after loading the job, in the same transaction. `send_draft` returns
   the queued row's `send_after` (key `wf:{run}:{step}:{channel}`), else None.
4. Route `client_app_draft` (POST `/app/c/<id>/drafts/<kind>/<job>`) and `client_app_inbox` (GET `/app/c/<id>/inbox`);
   both in `ENDPOINTS` (private, same origin, CSRF through `safely`).
5. Templates on `ui.css`: layout with tabs Home, Messages, Jobs; Home (Okay to send?, New messages, Today);
   Messages; conversation with one draft card; Jobs with one Done and More (No show, Confirm, Call); pick.
   `phone_app.css` deleted.
6. Tests: `tests/test_phone_app_drafts.py` (spec 9.4 items 1 to 6, 8, 11 to 13, path 8); the named change in
   `tests/test_crm_access.py`.

## Rulings

- Ruling (R20, spec 9.4 item 10): `tests/test_crm_access.py` `CLIENT_ALLOWED` old set {message.read, message.send,
  appointment.update, note.create, contact.create, contact.update}; new set the same plus draft.decide. Also
  `test_agent_never_even_if_listed` asserts draft.decide is in `AGENT_NEVER` (item 11).
- Ruling: the app layout loads only `ui.css` (not `capture.css`, which stays for the public pages until phase 5); the
  brand accent is passed as `--ui-brand`, the one style attribute the scans allow.
- Ruling: Home's Today is today's jobs in the business's own time zone (from the upcoming list); Jobs keeps today and
  coming up. Home's Done posts to the existing Jobs route (same form fields), so no new endpoint.
- Ruling: the "Okay. It goes out at 8:00 am." notice uses the zone the queue held it by (the customer's area code,
  else the business's zone, review I2); 60 seconds or more of wait shows the time, else "Sent.".
- Ruling: the draft card has a disabled hidden Send first so Enter never picks Skip (3b lesson).

## Review (one, Opus) and fix pass

0 Critical, 3 Important, 5 Minor; fixed with failing tests first (`test_review_*` in `tests/test_phone_app_drafts.py`):
I1 a draft already decided gives the notice "This one was already sent or skipped." (not a 404); I2 the time uses the
customer's zone; I3 the bar's words pick white or near black from the accent and app links inherit the text colour
(dark mode); M4 Today uses the store clock; M5 times with offsets are read correctly and a bad time never breaks Home;
M6 Done on Home stays on Home (`back`); M7 an end to end agent send from the app (stored text, one outbox row).
M8 needs no change beyond I1.
