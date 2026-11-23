# Email and phone service (project 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each client account gets a Twilio number (calls routed to the business, then Retell, with a missed-call text-back), two-way texting after A2P registration, email from its own domain with replies, one inbox, a send queue that respects consent and quiet hours, per-client usage, and number porting.

**Architecture:** New package `src/gambit/messaging/`. Providers (`TwilioApi`, `AwsApi`) are small classes over one signed HTTPS helper; every test uses fake providers (`messaging/fakes.py`), never the network. Data lives in `crm.db` (schema v2, additive). All writes go through `CrmService` (project 1) or a `MessagingService` that uses the same actor, permission and activity rules. Webhooks are public Flask routes under `/hooks/*` that verify signatures, store the raw event, then act. One daemon worker thread (lease in `crm.db`) sends the outbox, back-fills from Twilio and S3, and polls registrations.

**Tech Stack:** Python 3.13, Flask, sqlite3, `urllib`, `email`, `hmac`/`hashlib`, `cryptography` (already pinned: SNS signature check and Fernet), pytest.

**Spec:** `docs/superpowers/specs/2026-11-22-messaging-design.md` (and project 1's `2026-11-22-crm-foundation-design.md`). Read both; this plan does not repeat them.

**Precondition:** project 1 (`src/gambit/crm/`, `web/agency_routes.py`) is committed. If it is not, stop and tell the owner.

## Global Constraints

- No new dependencies. Only hosts: `api.twilio.com`, `messaging.twilio.com`, `trusthub.twilio.com`, `numbers.twilio.com`, `serverless.twilio.com`, `email.us-west-2.amazonaws.com`, `sns.us-west-2.amazonaws.com`, `s3.us-west-2.amazonaws.com` (plus `<bucket>.s3.us-west-2.amazonaws.com`). Anything else is refused by the HTTP helper.
- `GAMBIT_MESSAGING_MODE`: `demo` (fakes, local outbox folder, no network) or `live`. Default `demo` unless `GAMBIT_DEPLOY_ENV` is production. Tests always demo or injected fakes.
- Secrets (Twilio tokens, AWS keys, EIN, port PIN) stored only sealed with `GAMBIT_INTEGRATIONS_KEY` (Fernet); shown masked; never logged. Messaging refuses to start in `live` without the key.
- Nothing contacts a customer unless every check passes **at send time**: channel set up (number approved for SMS / domain verified for email), consent (`sms` start needs `opted_in`; `email` start needs `opted_in` or `unknown`; any reply needs not `opted_out`; never an `undeliverable` address), quiet hours 08:00–21:00 customer local time for automatic and agent sends.
- STOP words (`STOP, STOPALL, UNSUBSCRIBE, CANCEL, END, QUIT`) record `sms` `opted_out` for that client; `START, YES, UNSTOP` record `opted_in`. Members cannot set `sms` to `opted_in` on a contact whose latest `sms` row came from a STOP (only START can).
- Missed-call text-back: once per caller per client per 24 h; only if SMS approved and not opted out; respects quiet hours (queued); body always ends "Reply STOP to opt out."
- Agents: `message.send` reply allowed only within 24 h of the contact's last inbound on that channel; otherwise, or for more than 25 contacts, queued for approval. Agents never get `messaging.setup`.
- Webhooks: public, no CSRF, `no-store`; refuse (403) unless the signature verifies; store the event before acting; duplicate event ids ignored; answer Twilio within its 15 s window.
- `/healthz` keeps saying nothing but ok/unavailable: it returns 503 when the worker heartbeat is older than 2 minutes (in live mode). Details are on the signed-in `/agency/health` page.
- Same rules as project 1: one transaction per action with activity rows; another agency's or a hidden client's record is 404; tests in pytest only; do not commit (owner reviews first); no dashes in page copy.

## Review Focus

1. **A webhook that arrives twice, late, or out of order** (Twilio status `delivered` before `sent`; the same `MessageSid` posted twice). Expect: one message row, status never moves backwards (`delivered` beats `sent`), no second inbox entry. Test in Task 4.
2. **Downtime across a customer's text and a status update.** Expect: after restart the back-fill adds the missed inbound text once and finalizes the outbound row's status and price. Test in Task 5.
3. **A queued message whose contact opts out, is deleted, or whose client is archived before it is due.** Expect: `cancelled` with the reason, never sent. Test in Task 5.
4. **A caller who is the business phone itself, or a withheld/anonymous caller** (`From` = `anonymous` / empty). Expect: business-phone calls are not treated as missed; anonymous callers go to Retell, get no text-back, and create no contact. Test in Task 6.
5. **An email reply with no matching token** (customer replies to an old thread, forwards it, or writes to a guessed address). Expect: matched by sender email within the client when the reply domain's client is known; otherwise held in an "Unmatched" list on `/agency/health`, never dropped. Test in Task 8.

---

### Task 1: Schema v2, agency messaging settings, mode

**Files:**
- Modify: `src/gambit/crm/store.py` (v2 migration), `src/gambit/crm/admin.py` (`set-messaging`, `show-messaging`)
- Create: `src/gambit/messaging/__init__.py`, `src/gambit/messaging/config.py`, `src/gambit/messaging/secrets.py`
- Test: `tests/test_messaging_store.py`, `tests/test_messaging_config.py`

**Interfaces:**
- `crm/store.py`: `SCHEMA_VERSION = 2`; a v1 file migrates in one `BEGIN IMMEDIATE` (add tables only, refuse any other shape); a new file gets v2 directly. New tables exactly as the spec's "Data" list: `agency_messaging, messaging_accounts, phone_numbers, email_domains, conversations, messages, calls, outbox, webhook_events, undeliverable, port_requests, usage, worker_lease`, plus `unmatched_email` (Review Focus 5). Every table except `worker_lease` and `webhook_events` has `agency_id` and (where per client) `client_id` with `ON DELETE CASCADE` to `client_accounts`. Unique: `phone_numbers(number)`, `messages(provider_id) WHERE provider_id <> ''`, `calls(twilio_sid)`, `webhook_events(provider, event_id)`, `outbox(idempotency_key)`, `email_domains(domain)`, `undeliverable(agency_id, channel, address)`. `messages.status` and `calls` use CHECK enums from the spec. AUTOINCREMENT ids as in v1.
- `messaging/secrets.py`: `Sealer(key: str)` with `seal(text: str) -> str`, `open(sealed: str) -> str`, `mask(text: str, keep: int = 4) -> str`.
- `messaging/config.py`: `MessagingConfig.from_env(env: Mapping[str, str]) -> MessagingConfig` with `mode: Literal["demo","live"]`, `reply_domain: str`, `public_url: str | None`, `outbox_dir: Path | None`; raises `MessagingConfigError` for live without `GAMBIT_INTEGRATIONS_KEY`, `GAMBIT_SES_REPLY_DOMAIN` or `GAMBIT_PUBLIC_URL`.
- `crm/admin.py set-messaging --agency N --twilio-sid --twilio-token --aws-key --aws-secret --bucket --sender-domain --sender-email` (each optional; reads `--twilio-token`/`--aws-secret` from a prompt-free env var name if given as `env:NAME`); `show-messaging --agency N` prints masked values.

- [ ] **Step 1: Write failing tests:** `test_new_file_is_v2` (all v1 + v2 tables, `user_version` 2); `test_v1_file_migrates_once_and_keeps_rows` (build a v1 file with the v1 schema text and one client, open → v2, row intact; reopen → no change); `test_unknown_shape_refused`; `test_seal_round_trip_and_mask` (`mask("AC1234567890")` → `"********7890"`); `test_live_needs_key_reply_domain_public_url`; `test_demo_is_default_outside_production`; `test_set_messaging_stores_sealed_and_show_masks` (raw token never appears in the db file bytes or stdout).
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Tests pass; project 1 tests still pass. **Step 5:** Report done (no commit).

### Task 2: Signed HTTPS helper, Twilio and AWS clients, fakes

**Files:**
- Create: `src/gambit/messaging/http.py`, `src/gambit/messaging/sigv4.py`, `src/gambit/messaging/twilio.py`, `src/gambit/messaging/aws.py`, `src/gambit/messaging/fakes.py`
- Test: `tests/test_messaging_clients.py`

**Interfaces:**
- `http.request(opener, method, url, *, headers=None, form=None, body=None, auth=None, timeout=15) -> tuple[int, dict, bytes]`: https only, host must be in `ALLOWED_HOSTS` (Global Constraints; bucket host by pattern), no redirects, 2 MB cap (25 MB for S3 objects), errors as `ProviderError(code, status)` with Solwise's own words (reuse `integrations.http.ProviderError`).
- `sigv4.sign(method, url, *, region, service, body: bytes, headers: dict, key_id, secret, now: datetime) -> dict[str, str]` (adds `Authorization`, `X-Amz-Date`, `X-Amz-Content-Sha256`).
- `twilio.TwilioApi(opener, account_sid, auth_token)` with methods (each a thin mapping to Twilio REST, form-encoded, JSON replies): `create_subaccount(name) -> dict`, `search_numbers(area_code: str, limit=10) -> list[dict]`, `buy_number(number, *, voice_url, voice_fallback_url, sms_url, sms_fallback_url, status_url) -> dict`, `update_number(sid, **urls)`, `release_number(sid)`, `send_sms(*, to, body, messaging_service_sid, status_url) -> dict`, `list_messages(*, since: datetime) -> list[dict]`, `list_calls(*, since) -> list[dict]`, `get_message(sid)`, `get_call(sid)`, `delete_recording(sid)`, `delete_message(sid)`, `fetch_media(url) -> tuple[str, bytes]`, `fetch_recording(sid) -> bytes`, `place_test_call(*, to, from_, twiml: str)`, messaging service (`create_messaging_service(name, inbound_url, status_url)`, `add_number_to_service`), Trust Hub / A2P (`create_customer_profile`, `create_end_user`, `attach`, `submit_profile`, `create_brand(profile_sid, a2p_profile_sid, *, sole_proprietor: bool)`, `create_campaign(service_sid, brand_sid, **fields)`, `get_brand(sid)`, `get_campaign(service_sid, sid)`, `send_sole_prop_otp`, `confirm_sole_prop_otp`), Serverless (`deploy_fallback(retell_number: str | None) -> str` creating/updating one service with functions `/voice-fallback` and `/sms-fallback`, returns the base URL), porting (`create_port_in(**fields) -> dict`, `get_port_in(sid) -> dict`). Every method takes/returns plain dicts; the exact request shape for each is asserted in tests.
- `aws.AwsApi(opener, key_id, secret, region="us-west-2", now=utcnow)`: `create_identity(domain) -> dict` (returns DKIM tokens), `get_identity(domain) -> dict`, `put_mail_from(domain, mail_from)`, `send_email(*, from_, to, reply_to, subject, text, html, headers: dict) -> str` (message id; raw MIME via SES v2 `SendEmail` `Content.Raw`), `get_object(bucket, key) -> bytes`, `list_objects(bucket, prefix, since) -> list[str]`, `delete_object(bucket, key)`, `confirm_subscription(url)`.
- `fakes.FakeTwilio` / `fakes.FakeAws`: same methods, in-memory, record every call in `.calls`, can be told to fail (`fail_next(code)`), and expose helpers to simulate inbound texts/calls and stored emails for the webhook and back-fill tests.

- [ ] **Step 1: Write failing tests:** `test_refuses_other_hosts_and_http`; `test_sigv4_matches_aws_example` (AWS's published "GET /?Param1=value1&Param2=value2" example for service `service`, region `us-east-1`, key `AKIDEXAMPLE`, secret `wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY`, 20150830T123600Z → its published signature); one request-shape test per Twilio method group (URL, method, form fields, basic auth) and per AWS method (URL, signed headers present); `test_error_text_never_echoes_reply` (reply body with a token → message has none of it); `test_fake_matches_real_method_names` (`set(dir(FakeTwilio)) ⊇ public methods of TwilioApi`).
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 3: Webhook verification and the event store

**Files:**
- Create: `src/gambit/messaging/verify.py`, `src/gambit/messaging/events.py`, `src/gambit/web/hooks_routes.py`
- Modify: `src/gambit/web/app.py` (register hooks; add their endpoints to the public set, exempt from sign-in, CSRF and the paywall)
- Test: `tests/test_messaging_verify.py`

**Interfaces:**
- `verify.twilio_ok(url: str, form: Mapping[str, str], signature: str, auth_token: str) -> bool` (HMAC-SHA1 over URL + sorted key+value, base64; constant-time compare). URL is the public URL Twilio called (`GAMBIT_PUBLIC_URL` + path + query), not `request.url`.
- `verify.token_for(account_sid) -> str | None`: the client's sealed sub-account token or the agency main token; unknown → None → 403.
- `verify.sns_ok(message: dict, fetch_cert: Callable[[str], bytes]) -> bool`: SignatureVersion 1 (SHA1) and 2 (SHA256), cert URL must be `https://sns.us-west-2.amazonaws.com/...pem`, builds the canonical string for `Notification` and `SubscriptionConfirmation`, verifies with `cryptography`. Certs cached in memory by URL.
- `events.EventStore(store)`: `record(provider, event_id, kind, payload: dict) -> int | None` (None if duplicate), `mark(id, status, error="")`, `due_retries(limit) -> list`, `purge(older_than_days=30)`.
- Routes (`hooks_routes.ENDPOINTS`): `POST /hooks/twilio/voice`, `/hooks/twilio/voice/after`, `/hooks/twilio/status`, `/hooks/twilio/sms`, `/hooks/ses/inbound`, `/hooks/ses/events`. Each: verify → record → hand to the handler named in later tasks (`calls.handle_voice`, etc.) → reply (TwiML or 200). Until a handler exists, respond 200 with empty TwiML.

- [ ] **Step 1: Write failing tests:** `test_twilio_signature_known_vector` (Twilio's documented example: URL `https://mycompany.com/myapp.php?foo=1&bar=2`, token `12345`, its params → `0/KCTR6DLpKmkAf8muzZqo1nDgQ=`); `test_altered_field_or_wrong_token_fails`; `test_unknown_account_sid_403`; `test_sns_signature_v1_and_v2_with_test_cert` (generate an RSA key + self-signed cert in the test, sign a message, verify; wrong host cert URL refused); `test_duplicate_event_ignored`; `test_hooks_are_public_no_csrf_no_store` (403 without signature, 200 with a valid one, no login redirect, `Cache-Control: no-store`); `test_body_never_logged_on_refusal` (caplog has no field values).
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 4: Conversations, messages, consent rules for sending

**Files:**
- Create: `src/gambit/messaging/service.py` (`MessagingService`), `src/gambit/messaging/rules.py`
- Modify: `src/gambit/crm/access.py` (actions `message.send`, `message.read`, `messaging.setup`; staff get send/read; agents never `messaging.setup`; agent `message.send` queues when not a 24 h reply or count > 25), `src/gambit/crm/service.py` (consent: members cannot set `sms` `opted_in` after a STOP-sourced opt-out; contact delete calls a hook that Task 10 fills)
- Test: `tests/test_messaging_rules.py`, `tests/test_messaging_conversations.py`

**Interfaces:**
- `rules.can_send(*, channel, consent_status, is_reply: bool, undeliverable: bool, channel_ready: bool) -> str | None` → `None` when allowed, else the reason (`"not opted in for texts"`, `"opted out"`, `"undeliverable"`, `"texting not approved yet"`, `"email domain not verified"`).
- `rules.next_allowed(now_utc: datetime, tz: str, start=8, end=21) -> datetime` (now if inside the window).
- `MessagingService(crm: CrmService, store, providers: Callable[[int], Providers], clock)`: `conversation_for(conn, agency_id, client_id, contact_id) -> int` (create on first use); `record_inbound(conn, *, agency_id, client_id, contact_id, channel, body, subject="", media=(), provider_id, at) -> int` (dedupe by provider id; bumps unread and `last_inbound_at`); `queue(actor, agency_id, client_id, contact_id, *, channel, body, subject="", automatic=False, idempotency_key=None) -> int` (through `CrmService._run` with action `message.send`; checks `can_send` now; sets `send_after` by quiet hours when `automatic` or actor is an agent); `update_status(conn, provider_id, status, price=None, error="")` (status only moves forward: queued < sending < sent < delivered; `failed`/`undelivered` final); `list_conversations(actor, agency_id, client_id, *, unread_only=False, channel=None, page=1)`; `get_conversation(actor, agency_id, client_id, conversation_id) -> dict` (messages and calls in time order; marks read); `unread_clients(actor, agency_id) -> set[int]`.

- [ ] **Step 1: Write failing tests:** table test for `can_send` (every row of the owner's rule: sms start unknown → refused; email start unknown → allowed; reply opted out → refused; undeliverable → refused); `test_quiet_hours_next_allowed` (21:30 Los Angeles → 08:00 next day; New York customer at 07:59 → 08:00); `test_member_reply_not_delayed_agent_reply_is`; `test_agent_send_outside_24h_queued_for_approval`; `test_agent_bulk_26_queued`; `test_status_never_moves_backwards_and_duplicate_ignored` (Review Focus 1); `test_member_cannot_opt_in_after_stop`; `test_other_agency_conversation_404`; `test_unknown_sender_creates_contact_with_source`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 5: Outbox, worker, back-fill, health

**Files:**
- Create: `src/gambit/messaging/outbox.py`, `src/gambit/messaging/worker.py`, `src/gambit/messaging/backfill.py`, `src/gambit/messaging/alerts.py`
- Modify: `src/gambit/web/app.py` (start the worker in live and demo modes when accounts are on; `/healthz` 503 on a stale heartbeat in live mode)
- Test: `tests/test_messaging_outbox.py`, `tests/test_messaging_backfill.py`

**Interfaces:**
- `outbox.claim_due(conn, now, limit=20) -> list[Row]` (atomic `queued → sending` with `claimed_at`); `outbox.send_one(row, providers, msg_service) -> None` (re-checks `can_send` and client not archived → `cancelled` with reason; sends; stores provider id; on transient error back to `queued` with `send_after` +1 / +5 / +30 min, `failed` after 3); `outbox.recover_stuck(conn, providers, now)` (rows `sending` > 10 min: ask the provider by idempotency key / provider id before any retry; never resend if the provider has it).
- `worker.Worker(store, msg_service, providers, clock, interval=5.0)`: `start()` (daemon thread), `stop()`, `tick()` (lease → claim/send → event retries → every 15 min back-fill → daily registration/port/domain polls → heartbeat → alerts). Lease: one `worker_lease` row; a holder whose heartbeat is older than 60 s can be taken over.
- `backfill.run(conn, providers, msg_service, since: datetime)`: Twilio messages and calls not yet stored → `record_inbound` / call rows; outbound rows not final → `update_status` with price; S3 objects not yet processed → inbound email handler (Task 8).
- `alerts.check(conn, now) -> list[str]` and `alerts.notify(...)`: heartbeat > 2 min, > 5 failed webhooks in 10 min, a send failed 3 times → email the agency owners via the agency sender in `agency_messaging`, at most once an hour per reason (stored in `worker_lease`'s notes column or a small `alerts` field).

- [ ] **Step 1: Write failing tests:** `test_due_row_sent_once_even_with_two_workers` (two `tick()`s racing via threads with a fake provider → one send); `test_queued_then_opted_out_is_cancelled`, `test_queued_then_contact_deleted_is_cancelled`, `test_queued_then_client_archived_is_cancelled` (Review Focus 3); `test_transient_failure_retries_then_fails`; `test_stuck_sending_not_resent_when_provider_has_it`; `test_backfill_adds_missed_inbound_once_and_finalizes_status_and_price` (Review Focus 2); `test_healthz_503_when_heartbeat_stale_live_only`; `test_alert_once_per_hour`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 6: Numbers and calls

**Files:**
- Create: `src/gambit/messaging/numbers.py`, `src/gambit/messaging/calls.py`, `src/gambit/messaging/forwarding.py` (carrier code text)
- Test: `tests/test_messaging_calls.py`

**Interfaces:**
- `numbers.ensure_subaccount(conn, agency_id, client_id, providers) -> str`; `numbers.search(actor, agency_id, client_id, area_code) -> list[dict]`; `numbers.buy(actor, agency_id, client_id, number) -> int` (action `messaging.setup`; deploys the Serverless fallback, sets voice/sms URLs and fallbacks, records monthly price and usage); `numbers.update_routing(actor, agency_id, client_id, number_id, *, mode, business_phone, ring_seconds, retell_number, textback, recording, screening)` (redeploys fallback env when `retell_number` changes); `numbers.release(actor, agency_id, client_id, number_id, confirm: str)`; `numbers.test_call(actor, agency_id, client_id, number_id, to: str)`.
- `calls.handle_voice(conn, form, cfg) -> str` (TwiML): mode `forwarding` → caller is the business phone → just connect to Retell (no text-back); anonymous/empty `From` → Retell, no contact, no text-back; else log call as missed, queue text-back (rules below), `<Dial>` Retell (record + announcement if recording) or `<Record>` voicemail. Mode `main_line` → `<Dial timeout=ring_seconds action=/hooks/twilio/voice/after>` business phone with a screening `<Number url=...>` whisper ("Call for {business}, press 1 to answer") when screening on.
- `calls.handle_after(conn, form, cfg) -> str`: answered (DialCallStatus completed and screening confirmed) → log answered; otherwise the missed path.
- `calls.queue_textback(conn, agency_id, client_id, contact_id, caller, now)`: Global Constraints rules; idempotency key `textback:{client}:{caller}:{yyyy-mm-dd-hh}`; automatic → quiet hours.
- Recordings: `calls.recording_bytes(actor, agency_id, client_id, call_id) -> bytes` (proxy; members only).

- [ ] **Step 1: Write failing tests:** TwiML snapshot tests for each branch (forwarding missed with/without Retell, recording on adds the announcement, main_line with screening, after-dial answered vs not); `test_business_phone_calling_in_is_not_missed` and `test_anonymous_caller_no_contact_no_textback` (Review Focus 4); `test_textback_once_per_24h`, `test_textback_not_when_opted_out_or_unapproved`, `test_textback_queued_in_quiet_hours`; `test_buy_sets_urls_and_fallback`; `test_retell_change_redeploys_fallback`; `test_recording_proxy_404_for_other_client`; `test_staff_cannot_buy_or_release`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 7: Texting registration and SMS

**Files:**
- Create: `src/gambit/messaging/a2p.py`, `src/gambit/messaging/sms.py`
- Test: `tests/test_messaging_sms.py`

**Interfaces:**
- `a2p.submit(actor, agency_id, client_id, form: dict) -> None` (action `messaging.setup`; `form["kind"]` is `standard` (needs EIN, legal name, business type, address, website, contact, use case, 2 sample messages, opt-in description) or `sole_proprietor` (name, address, mobile for the code, email, use case, samples); validates and seals EIN; creates the messaging service and adds the number; submits profile, brand, campaign; status `submitted`); `a2p.confirm_code(actor, ..., code)` (sole proprietor); `a2p.refresh(conn, agency_id, client_id, providers)` → status `in_review` / `approved` / `rejected` + reason; `a2p.sms_ready(conn, client_id) -> bool`.
- `sms.handle_inbound(conn, form, cfg) -> str` (stores, matches/creates contact, STOP/START consent rows with the text as evidence, empty TwiML reply); `sms.handle_status(conn, form)` → `update_status` + price + usage; `sms.send_row(row, providers)` used by the outbox.

- [ ] **Step 1: Write failing tests:** `test_standard_needs_ein_sole_prop_does_not`; `test_ein_stored_sealed_and_masked`; `test_submit_request_order` (profile → brand → service → campaign, against the fake); `test_refresh_rejected_shows_reason`; `test_cannot_send_sms_until_approved_but_inbound_arrives`; `test_stop_then_start` (consent rows and evidence); `test_status_callback_updates_usage`; `test_mms_media_proxied_for_members_only`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 8: Email

**Files:**
- Create: `src/gambit/messaging/email_domains.py`, `src/gambit/messaging/email_send.py`, `src/gambit/messaging/email_inbound.py`
- Test: `tests/test_messaging_email.py`

**Interfaces:**
- `email_domains.add(actor, agency_id, client_id, domain, from_name, local_part) -> dict` (SES identity + custom MAIL FROM `mail.<domain>`; returns DNS records: 3 DKIM CNAMEs, MAIL FROM MX `feedback-smtp.us-west-2.amazonses.com` priority 10 and TXT `v=spf1 include:amazonses.com ~all`, suggested DMARC TXT `v=DMARC1; p=none;` when the domain has none); `check(...) -> str` (`pending`, `verified`, `failed`).
- `email_send.build(row, client, domain, conversation_id, reply_domain, secret) -> bytes` (MIME: From, To, Subject, `Reply-To: c{conversation}.{token}@{reply_domain}`, `List-Unsubscribe` + `List-Unsubscribe-Post`, footer with business name, postal address and unsubscribe link); `email_send.send_row(row, providers)` (adds usage at the SES rate, $0.10 per 1,000, as micro-USD).
- `email_inbound.handle_notification(conn, sns_message, providers)`: SubscriptionConfirmation → confirm (only for the configured topic ARN); Notification → fetch the S3 object, parse, find conversation by `Reply-To` token in `To`/`Cc`; else by sender email within the client that owns the token's client prefix; else `unmatched_email` (Review Focus 5); strip quoted history (lines after "On ... wrote:" or `>`); keep text, list attachments; record processed key.
- `email_inbound.handle_event(conn, sns_message)`: Bounce (Permanent) → `undeliverable`; Complaint → `opted_out` email with source `complaint`.
- Unsubscribe page: `GET/POST /u/e/<token>` → `opted_out` email for that contact (reuse the outreach token helper with a separate secret purpose).

- [ ] **Step 1: Write failing tests:** `test_dns_records_listed`; `test_cannot_send_until_verified`; `test_message_has_reply_to_token_footer_and_list_unsubscribe`; `test_reply_lands_in_conversation`; `test_unknown_token_matched_by_sender_or_unmatched` (Review Focus 5); `test_quoted_history_trimmed`; `test_bounce_marks_undeliverable_complaint_opts_out`; `test_subscription_confirm_only_for_configured_topic`; `test_unsubscribe_link_opts_out`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 9: Inbox, setup and usage pages

**Files:**
- Create: `src/gambit/web/messaging_routes.py`; templates `src/gambit/web/templates/agency/messaging.html`, `inbox.html`, `conversation.html`, `calls.html`, `usage.html`, `health.html`
- Modify: `src/gambit/web/templates/agency/_layout.html` (tabs: Inbox, Calls, Messaging (owner/admin), Usage), `contact.html` (conversation and calls), `base.html` (unread dot on "Clients"), `src/gambit/web/app.py` (register; endpoints in `PRIVATE_ENDPOINTS` and the billing exemption)
- Test: `tests/test_messaging_web.py`

**Interfaces:**
- Routes (all private, members only, POSTs CSRF + same origin): `GET/POST /agency/c/<client>/messaging` (ops: `search`, `buy`, `routing`, `test_call`, `a2p_submit`, `a2p_code`, `a2p_refresh`, `domain_add`, `domain_check`, `port_submit`, `release`), `GET /agency/c/<client>/inbox`, `GET/POST /agency/c/<client>/inbox/<conversation>` (POST = reply by channel), `GET /agency/c/<client>/calls`, `GET /agency/c/<client>/calls/<call>/recording`, `GET /agency/c/<client>/usage`, `GET /agency/usage`, `GET /agency/health` (owner/admin: worker heartbeat, queue, failed, last webhook, unmatched emails).
- Messaging page shows the 6-step checklist with each step's status and the carrier forwarding instructions from `forwarding.py`.

- [ ] **Step 1: Write failing tests:** `test_setup_page_owner_only`; `test_buy_flow_with_fake`; `test_inbox_lists_and_marks_read`; `test_reply_box_hidden_for_opted_out_channel`; `test_sms_reply_refused_until_approved_with_message`; `test_other_client_conversation_and_recording_404`; `test_unread_dot_in_nav`; `test_usage_totals`; `test_health_page_owner_only_no_secrets` (no token or key text in HTML); `test_post_needs_csrf` (every POST op).
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. Check in the browser with the scratch preview launcher (every DB in a temp folder, demo mode) at desktop and phone width. **Step 4:** Full suite passes. **Step 5:** Report done.

### Task 10: Deletes, porting, release

**Files:**
- Create: `src/gambit/messaging/porting.py`
- Modify: `src/gambit/crm/service.py` (contact delete: messages, calls, outbox rows, conversation deleted; queue provider deletions of recordings and message bodies as `outbox` maintenance rows; client delete: release numbers after the typed confirmation, then the project 1 cascade)
- Test: `tests/test_messaging_delete_port.py`

**Interfaces:**
- `porting.submit(actor, agency_id, client_id, form) -> int` (carrier, account number, PIN (sealed), billing name and address, a recent bill (PDF, held in memory, sent to Twilio's porting API, never stored), authorized person name and email, cell phone to ring after); `porting.refresh(conn, ..., providers)` → `submitted`, `waiting_for_signature`, `in_progress`, `foc_set` (with date), `completed` (switch the number to `main_line` with the cell phone as business phone), `rejected` + reason.
- Contact delete hook: `messaging_delete_contact(conn, agency_id, client_id, contact_id)`.

- [ ] **Step 1: Write failing tests:** `test_contact_delete_removes_messages_calls_outbox_and_asks_twilio` (fake records `delete_recording` / `delete_message`); `test_delete_leaves_no_contact_text_in_crm_db` (extend project 1's scan to the new tables); `test_client_delete_releases_numbers`; `test_port_states_and_completion_switches_mode`; `test_port_pin_sealed`.
- [ ] **Step 2:** Run → fails. **Step 3:** Implement. **Step 4:** Pass. **Step 5:** Report done.

### Task 11: Notes and deploy steps

**Files:**
- Modify: `docs/brain/00 Overview.md` (`messaging` module row, `/hooks/*` and messaging routes), `docs/brain/01 Architecture Rules.md` (the messaging exception and the reworded CRM rule, verbatim from the spec's Constraints), `docs/deploy-lightsail.md` (new section: Twilio upgrade + Trust Hub primary profile; AWS SES production access in us-west-2, agency domain verification, IAM user policy (SES send/identities, SNS confirm, S3 get/list/delete on the bucket), S3 bucket with 30-day lifecycle, SES receipt rule set on the reply domain (MX `inbound-smtp.us-west-2.amazonaws.com`), SNS topics for inbound and bounces/complaints with HTTPS subscriptions to `/hooks/ses/*` and a delivery policy retrying for about an hour; `set-messaging`; switch `GAMBIT_MESSAGING_MODE=live`; a free uptime monitor on `/healthz`).
- Test: none beyond the full suite.

- [ ] **Step 1:** Write the notes. **Step 2:** `python -m pytest -q` full suite green. **Step 3:** Report done with the list of what the owner must do outside Solwise before the live success check in the spec.
