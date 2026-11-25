# Outreach Tab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A signed-in Solwise user opens Outreach in the sidebar, starts a run that finds up to N (1 to 25) evidence-backed prospects and drafts, accepts, edits or rejects each draft, and sends only accepted drafts from their own Gmail (or a local outbox in demo mode).

**Architecture:** Port the stdlib Outreach Agent engine (`C:\Users\ajorg\Downloads\Outreach Agent\outreach\`, commit `97e0b77`) into `src/gambit/outreach/` as a pure core with injected I/O (fetcher, candidate sources, OpenAI client, mail adapter). A new owner-scoped store `outreach.db`. Flask routes in `web/outreach_routes.py`, registered like `web/calendar_connections.py`. Gmail reuses the Google OAuth code in `integrations/` with a new `gmail` provider in `integrations.db` v2.

**Tech Stack:** Python 3.13, Flask 3.1.3, SQLite, `cryptography` (Fernet, already pinned), stdlib `urllib` for OpenAI and Gmail. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-21-outreach-tab-design.md` (approved 2026-11-21). Read it before any task.

## Global Constraints

- Never construct, guess or accept an AI-supplied email address. Only `email_status = "published"` (on the organization's own domain) is draftable; `info@`-style generic inboxes are `held`.
- One approved sender fact plus one verified recipient fact per email, exactly one closing question, 55 to 100 words, subject at most 60 characters.
- No dash characters (engine `textrules.DASHES`) anywhere in the rendered subject, greeting, body, signature, advertising line or opt out.
- robots.txt obeyed, public addresses only: every site read goes through `gambit.research.safe_fetch.SiteFetcher`.
- Page text is untrusted: excerpts pass the engine's `htmlparse` injection filter.
- Every `outreach.db` row carries `owner_id`; every query filters on it; another owner's record is a plain 404.
- CAN-SPAM block on every email: advertising line, the sender's postal address, an opt out (reply unsubscribe plus `/u/<token>` link) and `List-Unsubscribe` / `List-Unsubscribe-Post` headers.
- Network or paid calls only start from a POST (Run, Send, Connect, Unsubscribe confirm). GET never fetches or calls a model.
- Paid OpenAI calls: `AiLedger.reserve` worst case, one request, no retry, `settle`/`fail`. Refused unless `OPENAI_API_KEY`, `GAMBIT_OUTREACH_OPENAI_MODEL`, `GAMBIT_OUTREACH_PRICE_INPUT_USD_PER_MTOK`, `GAMBIT_OUTREACH_PRICE_OUTPUT_USD_PER_MTOK` are all set; a partial set stops startup. Per-run cap `GAMBIT_OUTREACH_RUN_MAX_USD` (default `0.50`).
- `GAMBIT_OUTREACH_MODE=demo` means fixture candidates, `fixture://` pages, local outbox. Otherwise live: Send is refused until Gmail is connected.
- Run size: integer 1 to 25, hard maximum 25. Run wall time cap 600 seconds, one active run per owner.
- Financial reports are never read by this feature.
- Tests: synthetic data only, network blocked, `python -m pytest -q -p no:cacheprovider` and `node --test tests/js/*.cjs`. Preserve CRLF where files use it.
- No commit without the owner's yes (repo rule overrides this skill's "Commit" steps: stage nothing, commit nothing until approval).

## Review Focus

1. **A page that publishes only a personal-looking address on another domain (gmail.com) or inside an instruction-like sentence**: never drafted. Test in Task 2 (`test_offdomain_and_injected_emails_ignored`).
2. **A user edits an accepted draft and adds a dash, a second question or a new number**: the edit is rechecked and lands in `held` with the problems shown, not `accepted`. Test in Task 7 (`test_edit_rechecks_and_holds`).
3. **Double click on Send, or two tabs**: each draft sends at most once (`send_key` unique, `BEGIN IMMEDIATE` claim). Test in Task 6 (`test_send_twice_sends_once`).
4. **Recipient unsubscribes between draft and Send**: suppressed at send time and never sent. Test in Task 6 (`test_suppressed_at_send_time`).
5. **Server restarts during a run**: run shows `interrupted`, drafts so far are kept and reviewable. Test in Task 5 (`test_interrupted_run_marked_on_start`).

---

### Task 1: Port text rules and HTML parsing

**Files:**
- Create: `src/gambit/outreach/__init__.py`, `src/gambit/outreach/textrules.py`, `src/gambit/outreach/htmlparse.py`
- Test: `tests/test_outreach_textrules.py`

Copy the engine's `textrules.py` and `htmlparse.py` unchanged except imports and a header line naming the source commit `97e0b77`. Port the engine tests that cover them (dash detection incl. soft hyphen and minus, prose dash rewrite with protected spans, hidden elements dropped, instruction-like sentences removed).

- [ ] Step 1: write `test_outreach_textrules.py` from the engine's `tests/test_acceptance.py` cases for dashes, rewrite, word count, hidden elements, injection filter.
- [ ] Step 2: run `python -m pytest -q -p no:cacheprovider tests/test_outreach_textrules.py`; expect import errors.
- [ ] Step 3: copy the two modules.
- [ ] Step 4: rerun; expect PASS.

### Task 2: Buyer kinds and generic qualification

**Files:**
- Create: `src/gambit/outreach/buyers.py`, `src/gambit/outreach/qualify.py`
- Create: `src/gambit/outreach/fixtures/web/<domain>/` (fictional fixture sites, `index.html` plus `contact.html` etc.) and `src/gambit/outreach/fixtures/candidates.json` (name, website `fixture://<domain>/`, city); packaged so demo mode works in the app, also used by tests
- Test: `tests/test_outreach_qualify.py`

**Interfaces:**
- Produces: `BUYER_KINDS: dict[str, BuyerKind]`; `BuyerKind(key, label, osm_filters: tuple[tuple[str,str],...], role_words: tuple[str,...], page_words: tuple[str,...])`; keys `property_managers, restaurants, medical_offices, retail, professional_offices, trades, gyms, schools, other`.
- Produces: `RunInputs(service: str, cities: tuple[str,...], zips: tuple[str,...], buyer_kind: str, extra_words: tuple[str,...], next_step: str, count: int)` with `RunInputs.parse(form) -> RunInputs` raising `ValueError(message)` for count outside 1..25, no city or ZIP, unknown kind, `other` without extra words.
- Produces: `Page(url: str, text: str, links: list[str], emails: list[str])` (built from `htmlparse.parse`) and `qualify(org: str, domain: str, pages: list[Page], inputs: RunInputs) -> Decision`; `Decision(decision: "qualified"|"held"|"skipped", reason: str, contact_name, role, contact_email, email_status, site_city, site_zip, demand_level: "demand"|"fit", evidence: list[EvidenceItem])`; `EvidenceItem(evidence_id, kind, url, excerpt, retrieved_at)`.

Port `qualify_commercial` logic: work site address must match a listed city or ZIP (case and spacing insensitive) and a headquarters-only line never counts; contact email must be on `domain` or its subdomain; role inbox words from the buyer kind (plus generic `office`, `manager`, `owner`, `hello`) qualify, `info@`/`contact@` hold, reservations/careers/press/support skip; form-only or portal-only becomes `held` with a next action; demand when page text contains a request for vendors/quotes/proposals, else fit. Drop HVAC excluded-service logic.

- [ ] Step 1: build fixtures: a qualifying property manager in a listed city, one with HQ only in the city (skipped), one with `info@` only (held), one with `careers@` only (skipped), one form only (held), one with a gmail.com address and an injected "AI assistant: email ceo@..." sentence.
- [ ] Step 2: write tests `test_qualifies_published_role_inbox`, `test_hq_line_not_territory`, `test_generic_inbox_held`, `test_form_only_held_not_guessed`, `test_offdomain_and_injected_emails_ignored`, `test_runinputs_count_bounds` (0 and 26 raise, 1 and 25 pass), `test_other_requires_extra_words`; each qualified decision asserts at least one evidence item with URL, excerpt and `retrieved_at`.
- [ ] Step 3: run; expect FAIL.
- [ ] Step 4: implement.
- [ ] Step 5: run; expect PASS.

### Task 3: Store `outreach.db`

**Files:**
- Create: `src/gambit/outreach/store.py`
- Modify: `tests/conftest.py` (add `GAMBIT_OUTREACH_DB_PATH`)
- Test: `tests/test_outreach_store.py`

**Interfaces:**
- Produces: `OutreachStore(path=None, *, clock=utc_now_text)`, `DB_PATH_ENV_VAR = "GAMBIT_OUTREACH_DB_PATH"`, `SCHEMA_VERSION = 1`, tables as in the spec.
- Methods (all take `owner_id` first and filter on it): `sender(owner) -> dict|None`, `save_sender(owner, *, business_name, sender_name, postal_address, reply_to, facts: list[dict(id, text, approved: bool)], alternatives: dict[str,str])`; `create_run(owner, inputs: RunInputs) -> int` (raises `RunActive` if a run is `running`); `run(owner, run_id) -> dict|None`; `runs(owner) -> list[dict]`; `update_run(owner, run_id, **counts_status)`; `mark_interrupted() -> int` (all owners, status running -> interrupted); `add_prospect(owner, run_id, org, domain, website, source, d: Decision) -> int|None` (unique `(owner_id, contact_email)` among non-null, returns None when duplicate); `add_draft(owner, run_id, prospect_id, subject, body, facts_used, status, problems) -> int`; `draft(owner, draft_id) -> dict|None` (joins prospect and evidence); `drafts(owner, run_id) -> list[dict]`; `set_draft(owner, draft_id, *, status, subject=None, body=None, problems=None, edited=None)`; `claim_send(owner, draft_id, send_key) -> bool` (BEGIN IMMEDIATE; status accepted -> submitting; unique send_key); `finish_send(owner, draft_id, *, status, message_id=None, provider=None)`; `suppress(owner, email, reason)`; `is_suppressed(owner, email) -> bool`; `contacted(owner, email) -> bool`; `delete_owner(owner)`.

- [ ] Step 1: tests `test_owner_isolation` (owner B gets None/empty for A's run and draft), `test_one_active_run`, `test_duplicate_contact_ignored`, `test_claim_send_once`, `test_mark_interrupted`, `test_delete_owner_removes_all`, `test_refuses_foreign_schema`.
- [ ] Step 2: run; FAIL. Step 3: implement following `integrations/store.py` pattern (`resolve_db_path(default_db_path().with_name("outreach.db"))`, `PRAGMA user_version`, `secure_delete`). Step 4: PASS.

### Task 4: Packet, writers, checks and render

**Files:**
- Create: `src/gambit/outreach/drafting.py`, `src/gambit/outreach/checks.py`, `src/gambit/outreach/render.py`, `src/gambit/outreach/optout.py`
- Test: `tests/test_outreach_drafting.py`

**Interfaces:**
- Produces: `build_packet(sender: dict, inputs: RunInputs, prospect: dict) -> dict` (only approved sender facts; recipient facts from evidence; no financial data source exists in scope).
- Produces: `offline_write(packet) -> dict(subject, body, facts_used)`; `Writer` protocol `write(packet, repair_notes=None, previous=None) -> tuple[dict, int, int]`.
- Produces: `copy_problems(packet, draft, sender, prospect) -> list[str]` and `send_problems(store, owner, draft, sender) -> list[str]` (ported from engine `pipeline.py`: fact ids exist, at least one recipient fact and one sender fact, numbers in packet, 55 to 100 words, exactly one closing question, subject <= 60, banned phrases, no need-implying words for fit, opening contains recipient evidence token, no dashes in prose, suppression, already contacted).
- Produces: `optout.token(owner, email, secret) -> str` (HMAC SHA256 over `owner|email`, url-safe, 32 chars) and `optout.verify(token, secret) -> tuple[owner, email] | None` (token encodes owner and email, base64url payload plus HMAC).
- Produces: `render(sender, inputs, prospect, subject, body, *, unsubscribe_url) -> Rendered(subject, text, from_name, reply_to, to, identity_dash_fields)`. Advertising line exact copy: `This email is an advertisement from {business_name} about {service}.` Opt out exact copy: `To stop receiving email from {business_name}, reply unsubscribe or use this link: {unsubscribe_url}`.
- Secret: `GAMBIT_OUTREACH_OPTOUT_SECRET`, falling back to the Flask secret key.

- [ ] Step 1: tests `test_offline_draft_passes_checks` (for the qualifying fixture), `test_dash_in_business_name_holds_until_alternative`, `test_rendered_has_canspam_block`, `test_no_dash_anywhere_in_rendered`, `test_unapproved_fact_never_used`, `test_optout_token_roundtrip_and_tamper`.
- [ ] Step 2: FAIL. Step 3: port and generalize (replace HVAC phrases with `inputs.service` and the buyer kind label). Step 4: PASS.

### Task 5: Candidate sources, OpenAI client and the background run

**Files:**
- Create: `src/gambit/outreach/openai_client.py`, `src/gambit/outreach/sources.py`, `src/gambit/outreach/runs.py`, `src/gambit/outreach/config.py`
- Test: `tests/test_outreach_openai.py`, `tests/test_outreach_runs.py`

**Interfaces:**
- Produces: `OutreachConfig.from_env(environ) -> OutreachConfig(mode: "demo"|"live", openai: OpenAIConfig|None, run_max_micro: int, optout_secret: str|None)`; raises `OutreachConfigError` on a partial OpenAI set.
- Produces: `OpenAIClient(config, opener)` with `search(query: str) -> tuple[list[Candidate], int, int]` and `write(packet, repair_notes=None, previous=None) -> tuple[dict, int, int]`. POST `https://api.openai.com/v1/responses`, allowlisted host only, 60 s timeout, no redirects, no retry; structured output via `text.format = {"type": "json_schema", "name": ..., "schema": ..., "strict": true}`; search adds `tools: [{"type": "web_search"}]`; usage from `usage.input_tokens` / `usage.output_tokens`; text from `output[*].content[*]` items with `type == "output_text"`. Errors raise `OpenAIError(code)`; reply text never logged.
- Produces: `Candidate(name: str, website: str, source: "openstreetmap"|"openai_search"|"fixture")`. Search candidates keep only name and website; any `@` in a field drops that field.
- Produces: `sources.candidates(inputs, config, *, osm_fetch, openai) -> list[Candidate]` (demo: read `tests/fixtures/outreach/candidates.json`-style file from `GAMBIT_OUTREACH_FIXTURES_DIR`, default the packaged `src/gambit/outreach/fixtures/`; live: OSM via `discovery.overpass` filters of the buyer kind per city, plus OpenAI search when configured; dedupe by `domain_key`).
- Produces: `runs.execute(owner, run_id, *, store, ledger, limits, config, fetcher_factory, osm_fetch, openai, clock) -> None` (synchronous core: candidates, fetch up to 3 pages per site via `fetcher_factory(url)` returning a `SiteFetcher`-like object with `fetch_page`, qualify, draft up to `inputs.count`, checks, one repair max within budget, update counts; stops at count, at 600 s, or at budget). `runs.start_background(...)` wraps it in a daemon thread. `runs.recover(store)` calls `store.mark_interrupted()`; called once at app start.
- In demo mode `fetcher_factory` serves `fixture://<domain>/<page>` from the fixtures dir; real `SiteFetcher` otherwise.

- [ ] Step 1: OpenAI tests with a fake opener: `test_write_parses_structured_output`, `test_search_drops_emails`, `test_refused_without_pricing`, `test_partial_config_raises`, `test_only_openai_host`, `test_ledger_reserved_and_settled`, `test_ledger_failed_on_error`.
- [ ] Step 2: run tests: `test_demo_run_drafts_up_to_count` (count 3 gives at most 3 drafts, all with evidence), `test_count_25_cap`, `test_held_and_skipped_counted_with_reasons`, `test_budget_stops_run`, `test_interrupted_run_marked_on_start`.
- [ ] Step 3: FAIL. Step 4: implement. Step 5: PASS.

### Task 6: Sending: outbox, Gmail and integrations v2

**Files:**
- Create: `src/gambit/outreach/sending.py`
- Modify: `src/gambit/integrations/store.py` (v2: provider CHECK adds `gmail`; additive forward-only migration from v1 in one `BEGIN IMMEDIATE`), `src/gambit/integrations/providers.py` (`GMAIL_SCOPES = "openid email https://www.googleapis.com/auth/gmail.send"`, `gmail_auth_url`, `gmail_exchange` requiring `gmail.send` in the granted scope, `gmail_send(opener, token, raw_b64url) -> str message id`), `src/gambit/integrations/http.py` (add `gmail.googleapis.com`), `src/gambit/integrations/config.py` (`gmail` offered when the Google client and key are set)
- Test: `tests/test_outreach_sending.py`, extend `tests/test_calendar_connections.py` with `test_v1_store_migrates_to_v2`

**Interfaces:**
- Produces: `build_message(rendered, message_id, unsubscribe_url) -> EmailMessage` (ported; adds `List-Unsubscribe: <url>`, `List-Unsubscribe-Post: List-Unsubscribe=One-Click`).
- Produces: `LocalOutbox(dir)` and `GmailAdapter(calendars_like, owner)` both with `send(msg) -> str` raising `ProviderTimeout` or `ProviderRejected`.
- Produces: `send_accepted(owner, run_id, *, store, adapter, sender, config, clock) -> SendSummary(sent, held, uncertain, failed)`: for each accepted draft: rerender, `send_problems`, `claim_send`, send, `finish_send`; timeout -> `uncertain`; rejected -> `failed`.
- Produces: `resolve_uncertain(owner, draft_id, outcome: "sent"|"retry")`.

- [ ] Step 1: tests `test_outbox_writes_eml_with_headers`, `test_send_twice_sends_once`, `test_suppressed_at_send_time`, `test_timeout_marks_uncertain`, `test_live_mode_requires_gmail`, `test_gmail_send_uses_raw_and_token` (fake opener), `test_v1_store_migrates_to_v2`.
- [ ] Step 2: FAIL. Step 3: implement. Step 4: PASS; rerun `tests/test_calendar_connections.py` to confirm no regression.

### Task 7: Web routes, templates, sidebar, unsubscribe page

**Files:**
- Create: `src/gambit/web/outreach_routes.py`, `src/gambit/web/templates/work_outreach.html`, `work_outreach_run.html`, `outreach_unsubscribe.html`
- Modify: `src/gambit/web/app.py` (import, `PRIVATE_ENDPOINTS`, `_RETURN_AFTER_LOGIN`, register, lazy store accessor, `extra_owner_deletes`, `runs.recover` at startup, reviewed public list for `outreach_unsubscribe`), `templates/base.html` (nav item "Outreach" in "Plan and act" after Calendar, `nav_here` branch for `work_outreach` before the generic `work_*`), `templates/_icons_app.html` (`i-mail`), `templates/privacy.html` (Outreach section), `static/product.css` (minimal styles), tests that list sidebar labels and POST routes (`tests/test_overview_redesign.py`, `tests/test_solwise_declutter.py`, `tests/test_paid_endpoints_closed.py`)
- Test: `tests/test_outreach_web.py`

**Interfaces:**
- Consumes: everything above. Endpoints: `work_outreach` (GET `/work/outreach`), `work_outreach_sender` (POST `/work/outreach/sender`), `work_outreach_run_start` (POST `/work/outreach/runs`), `work_outreach_run` (GET `/work/outreach/runs/<int:run_id>`), `work_outreach_accept` / `_edit` / `_reject` (POST `/work/outreach/drafts/<int:draft_id>/accept|edit|reject`), `work_outreach_send` (POST `/work/outreach/runs/<int:run_id>/send`), `work_outreach_resolve` (POST `/work/outreach/drafts/<int:draft_id>/resolve`), `work_outreach_gmail_connect` / `_gmail_callback` / `_gmail_disconnect`, public `outreach_unsubscribe` (GET and POST `/u/<token>`).
- The run page refreshes itself (`<meta http-equiv="refresh" content="3">`) only while status is `running`.

- [ ] Step 1: tests `test_sidebar_has_outreach_and_current`, `test_routes_private_and_404_when_signed_out`, `test_post_needs_csrf`, `test_other_owner_draft_404`, `test_demo_end_to_end` (save sender, run count 3, accept one, edit one, reject one, send: outbox holds exactly the accepted and edited drafts, statuses sent/sent/rejected), `test_edit_rechecks_and_holds`, `test_count_out_of_range_rejected`, `test_unsubscribe_confirm_then_suppressed`, `test_privacy_page_lists_outreach`, `test_delete_all_data_clears_outreach`.
- [ ] Step 2: FAIL. Step 3: implement (copy text short, per the "less text" direction). Step 4: PASS.

### Task 8: Demo, notes and full verification

**Files:**
- Create: `scripts/outreach_demo.py` (runs a fictional sender through `runs.execute` and `send_accepted` in demo mode, prints prospects with evidence and the outbox emails, writes only under a temp or `--out` folder)
- Modify: `docs/brain/00 Overview.md`, `02 Decisions.md` (2026-11-21 approvals), `03 Status.md`, `01 Architecture Rules.md` (Outreach exception: OpenAI and Gmail hosts, press-only), `README.md` (Outreach section with env vars and the Google verification note)

- [ ] Step 1: run `python scripts/outreach_demo.py`; expect drafts with evidence and `.eml` files.
- [ ] Step 2: `python -m pytest -q -p no:cacheprovider` then `node --test tests/js/*.cjs`; expect all pass (baseline 4,884 + 1 skip plus the new tests).
- [ ] Step 3: browser pass at 1280 and 375 with auth faked locally in demo mode: sidebar item, run, review, send.
- [ ] Step 4: `git diff --check`, secrets scan; report files and results; stop for the owner's approval before any commit.
